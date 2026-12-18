import time
import pytest
import requests
from conftest import BASE_URL, Base, Secret, USES_GO_DTABLE_SERVER, base_operations_schema, user_account_operations
from schemathesis import Case

from test_base_operations import append_rows, create_table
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


def _format_as_duration(base: Base, table_name: str, column_name: str):
    """Format a numeric formula or link-formula column as duration."""
    column = next(c for c in _get_table(base, table_name)['columns'] if c['name'] == column_name)
    # modify_column_type replaces the column data, so the existing data must be sent as well
    body = {
        'op_type': 'modify_column_type',
        'table_name': table_name,
        'column': column_name,
        'new_column_type': column['type'],
        'column_data': {**column['data'], 'format': 'duration', 'duration_format': 'h:mm'},
    }
    case: Case = base_operations_schema.find_operation_by_id('updateColumn').Case(
        path_parameters={'base_uuid': base.uuid},
        headers={'Authorization': f'Bearer {base.token}'},
        body=body,
    )
    response = case.call()
    assert response.status_code == 200


@pytest.mark.slow
@pytest.mark.xfail(
    raises=AssertionError,
    reason="Common dataset sync creates a number column with format 'duration' for a rollup (sum) of a duration "
           "column, which dtable-server rejects ('column ... type number data ... invalid')",
)
@pytest.mark.parametrize('summarized_column_type', ['duration', 'formula'])
def test_importCommonDataset_rollup_of_duration_column(base: Base, account_token: Secret, summarized_column_type: str):
    table_name = f'test_dataset_duration_{summarized_column_type}_source'
    linked_table_name = f'test_dataset_duration_{summarized_column_type}_linked'
    dataset_name = f'test_dataset_duration_{summarized_column_type}'
    if summarized_column_type == 'duration':
        create_table(base, linked_table_name, [
            {'column_name': 'name', 'column_type': 'text'},
            {
                'column_name': 'duration',
                'column_type': 'duration',
                'column_data': {'format': 'duration', 'duration_format': 'h:mm'},
            },
        ])
        linked_row_ids = append_rows(base, linked_table_name, [
            {'name': 'linked-1', 'duration': 3600},
            {'name': 'linked-2', 'duration': 1800},
        ])
    else:
        create_table(base, linked_table_name, [
            {'column_name': 'name', 'column_type': 'text'},
            {'column_name': 'start', 'column_type': 'date', 'column_data': {'format': 'YYYY-MM-DD HH:mm'}},
            {'column_name': 'end', 'column_type': 'date', 'column_data': {'format': 'YYYY-MM-DD HH:mm'}},
        ])
        linked_row_ids = append_rows(base, linked_table_name, [
            {'name': 'linked-1', 'start': '2026-01-01 10:00', 'end': '2026-01-01 11:00'},
            {'name': 'linked-2', 'start': '2026-01-01 10:00', 'end': '2026-01-01 10:30'},
        ])
        _insert_formula_column(base, linked_table_name, 'duration', 'dateDif({start}, {end}, "S")')
        _format_as_duration(base, linked_table_name, 'duration')
    create_table(base, table_name, [{'column_name': 'name', 'column_type': 'text'}])
    row_ids = append_rows(base, table_name, [{'name': 'source'}])

    path_parameters = {'base_uuid': base.uuid}
    headers = {'Authorization': f'Bearer {base.token}'}
    body = {
        'table_name': table_name,
        'column_name': 'link',
        'column_type': 'link',
        'column_data': {'table': table_name, 'other_table': linked_table_name},
    }
    case: Case = base_operations_schema.find_operation_by_id('insertColumn') \
        .Case(path_parameters=path_parameters, headers=headers, body=body)
    response = case.call()
    assert response.status_code == 200

    body = {
        'table_id': _get_table(base, table_name)['_id'],
        'other_table_id': _get_table(base, linked_table_name)['_id'],
        'link_id': response.json()['data']['link_id'],
        'other_rows_ids_map': {row_ids[0]: linked_row_ids},
    }
    case: Case = base_operations_schema.find_operation_by_id('createRowLink') \
        .Case(path_parameters=path_parameters, headers=headers, body=body)
    response = case.call()
    assert response.status_code == 200

    body = {
        'table_name': table_name,
        'column_name': 'duration-sum',
        'column_type': 'link-formula',
        'column_data': {
            'formula': 'rollup',
            'link_column': 'link',
            'summary_column': 'duration',
            'summary_method': 'sum',
        },
    }
    case: Case = base_operations_schema.find_operation_by_id('insertColumn') \
        .Case(path_parameters=path_parameters, headers=headers, body=body)
    response = case.call()
    assert response.status_code == 200

    # insertColumn ignores format settings of link-formula columns
    _format_as_duration(base, table_name, 'duration-sum')

    _publish_and_import_dataset(base, account_token, table_name, dataset_name)

    row = _get_only_row(base, dataset_name)
    # Durations are stored in seconds: 1:00 + 0:30
    assert row.get('duration-sum') == 5400


@pytest.mark.slow
@pytest.mark.xfail(
    raises=AssertionError,
    reason="Common dataset sync creates a number column with format 'number' for a formula column formatted as "
           "duration: the duration format is lost",
)
def test_importCommonDataset_formula_formatted_as_duration(base: Base, account_token: Secret):
    table_name = 'test_dataset_formatted_formula_source'
    dataset_name = 'test_dataset_formatted_formula'
    create_table(base, table_name, [
        {'column_name': 'name', 'column_type': 'text'},
        {'column_name': 'start', 'column_type': 'date', 'column_data': {'format': 'YYYY-MM-DD HH:mm'}},
        {'column_name': 'end', 'column_type': 'date', 'column_data': {'format': 'YYYY-MM-DD HH:mm'}},
    ])
    append_rows(base, table_name, [{'name': 'source', 'start': '2026-01-01 10:00', 'end': '2026-01-01 11:30'}])
    _insert_formula_column(base, table_name, 'duration', 'dateDif({start}, {end}, "S")')
    _format_as_duration(base, table_name, 'duration')

    _publish_and_import_dataset(base, account_token, table_name, dataset_name)

    column = next(c for c in _get_table(base, dataset_name)['columns'] if c['name'] == 'duration')
    assert column['type'] == 'duration'
    assert column['data']['duration_format'] == 'h:mm'
    # Durations are stored in seconds: 1:30
    assert _get_only_row(base, dataset_name)['duration'] == 5400
