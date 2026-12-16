import time
import pytest
import requests
from conftest import BASE_URL, Base, Secret, USES_GO_DTABLE_SERVER, base_operations_schema, user_account_operations
from schemathesis import Case

from test_formula_columns import _create_linked_tables, _get_only_row, _get_table, _insert_formula_column


def _publish_and_import_dataset(base: Base, account_token: Secret, table_name: str, dataset_name: str):
    """Publish a table as common dataset and import it into the same base (as a new table named like the dataset)."""
    headers = {'Authorization': f'Bearer {account_token.value}'}
    body = {
        'dataset_name': dataset_name,
        'workspace_id': base.workspace_id,
        'dtable_name': base.name,
        'table_name': table_name,
        'view_name': _get_table(base, table_name)['views'][0]['name'],
    }
    case: Case = user_account_operations.find_operation_by_id('publishCommonDataset').Case(headers=headers, body=body)
    response = case.call()
    assert response.status_code == 200
    path_parameters = {'dataset_id': response.json()['id']}

    try:
        case: Case = user_account_operations.find_operation_by_id('importCommonDataset') \
            .Case(path_parameters=path_parameters, headers=headers, body={'dst_dtable_uuid': base.uuid})
        response = case.call()
        assert response.status_code == 200
        _wait_for_task(headers, response.json()['task_id'])
    finally:
        # Dataset names must be unique and datasets are not removed together with their base
        case: Case = user_account_operations.find_operation_by_id('deleteCommonDataset') \
            .Case(path_parameters=path_parameters, headers=headers)
        response = case.call()
        assert response.status_code == 200


def _wait_for_task(headers: dict, task_id: str):
    """Wait for an asynchronous dtable-events task. The status endpoint is not part of the spec."""
    deadline = time.monotonic() + 10
    while True:
        response = requests.get(f'{BASE_URL}/api/v2.1/dtable-io-status/', headers=headers, params={'task_id': task_id})
        assert response.status_code == 200
        if response.json()['is_finished']:
            return
        assert time.monotonic() < deadline, f'Task {task_id} did not finish in time'
        time.sleep(0.5)


@pytest.mark.slow
@pytest.mark.xfail(
    raises=AssertionError,
    reason="Common dataset sync does not convert the option IDs of select columns to names "
           "if a formula column reads the select column through a link",
)
def test_importCommonDataset_formula_with_linked_select_columns(base: Base, account_token: Secret):
    table_name = 'test_dataset_source'
    dataset_name = 'test_dataset'
    _create_linked_tables(base, table_name, linked_table_name='test_dataset_linked')
    _insert_formula_column(base, table_name, 'formula-single-select', '{link.single-select}')
    _insert_formula_column(base, table_name, 'formula-multiple-select', '{link.multiple-select}')

    _publish_and_import_dataset(base, account_token, table_name, dataset_name)

    row = _get_only_row(base, dataset_name)
    assert row['formula-single-select'] == 'option-1'
    # Works for text ('option-1, option-2') as well as multiple-select columns (['option-1', 'option-2'])
    assert 'option-1' in row['formula-multiple-select']
    assert 'option-2' in row['formula-multiple-select']


XFAIL_JS_LINK_FORMULA = pytest.mark.xfail(
    not USES_GO_DTABLE_SERVER,
    raises=AssertionError,
    reason="insertColumn (JS dtable-server) does not store the array_type of link-formula columns: common dataset sync "
           "creates a text column containing only the first option ID",
)


@pytest.mark.slow
@pytest.mark.parametrize('formula, column_parameter, column_data', [
    pytest.param('lookup', 'level1_linked_column', {}, marks=XFAIL_JS_LINK_FORMULA),
    pytest.param('findmax', 'searched_column', {'comparison_column': 'name'}, marks=XFAIL_JS_LINK_FORMULA),
    pytest.param('findmin', 'searched_column', {'comparison_column': 'name'}, marks=XFAIL_JS_LINK_FORMULA),
    pytest.param('rollup', 'summary_column', {'summary_method': 'concatenate'}),
], ids=['lookup', 'findmax', 'findmin', 'rollup'])
def test_importCommonDataset_link_formula_with_select_columns(
    base: Base, account_token: Secret, formula: str, column_parameter: str, column_data: dict,
):
    table_name = f'test_dataset_{formula}_source'
    dataset_name = f'test_dataset_{formula}'
    _create_linked_tables(base, table_name, linked_table_name=f'test_dataset_{formula}_linked')
    for column_name in ('single-select', 'multiple-select'):
        body = {
            'table_name': table_name,
            'column_name': column_name,
            'column_type': 'link-formula',
            'column_data': {'formula': formula, 'link_column': 'link', column_parameter: column_name, **column_data},
        }
        case: Case = base_operations_schema.find_operation_by_id('insertColumn').Case(
            path_parameters={'base_uuid': base.uuid},
            headers={'Authorization': f'Bearer {base.token}'},
            body=body,
        )
        response = case.call()
        assert response.status_code == 200

    _publish_and_import_dataset(base, account_token, table_name, dataset_name)

    row = _get_only_row(base, dataset_name)
    assert row['single-select'] == 'option-1'
    # Works for text ('option-1, option-2') as well as multiple-select columns (['option-1', 'option-2'])
    assert 'option-1' in row['multiple-select']
    assert 'option-2' in row['multiple-select']
