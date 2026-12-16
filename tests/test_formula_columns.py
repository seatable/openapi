import json
import pytest
import requests
import socketio
from conftest import BASE_URL, Base, base_operations_schema
from schemathesis import Case

from test_base_operations import append_rows, create_table


def _insert_formula_column(base: Base, table_name: str, column_name: str, formula: str) -> dict:
    body = {
        'table_name': table_name,
        'column_name': column_name,
        'column_type': 'formula',
        'column_data': {'formula': formula},
    }
    case: Case = base_operations_schema.find_operation_by_id('insertColumn').Case(
        path_parameters={'base_uuid': base.uuid},
        headers={'Authorization': f'Bearer {base.token}'},
        body=body,
    )
    response = case.call()
    assert response.status_code == 200

    return response.json()


def _get_table(base: Base, table_name: str) -> dict:
    case: Case = base_operations_schema.find_operation_by_id('getMetadata').Case(
        path_parameters={'base_uuid': base.uuid},
        headers={'Authorization': f'Bearer {base.token}'},
    )
    response = case.call()
    assert response.status_code == 200

    return next(t for t in response.json()['metadata']['tables'] if t['name'] == table_name)


def _get_only_row(base: Base, table_name: str) -> dict:
    case: Case = base_operations_schema.find_operation_by_id('listRows').Case(
        path_parameters={'base_uuid': base.uuid},
        headers={'Authorization': f'Bearer {base.token}'},
        query={'table_name': table_name, 'convert_keys': True},
    )
    response = case.call()
    assert response.status_code == 200

    rows = response.json()['rows']
    assert len(rows) == 1

    return rows[0]


def _create_linked_tables(base: Base, table_name: str, linked_table_name: str):
    """Create two tables with one row each, linked via the column "link"."""
    options = [
        {'id': '583774', 'name': 'option-1', 'color': '#9860E5', 'textColor': '#000000'},
        {'id': '585996', 'name': 'option-2', 'color': '#89D2EA', 'textColor': '#000000'},
    ]
    create_table(base, linked_table_name, [
        {'column_name': 'name', 'column_type': 'text'},
        {'column_name': 'single-select', 'column_type': 'single-select', 'column_data': {'options': options}},
        {'column_name': 'multiple-select', 'column_type': 'multiple-select', 'column_data': {'options': options}},
    ])
    create_table(base, table_name, [{'column_name': 'name', 'column_type': 'text'}])

    linked_row_ids = append_rows(base, linked_table_name, [
        {'name': 'linked', 'single-select': 'option-1', 'multiple-select': ['option-1', 'option-2']},
    ])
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


def _send_operation(base: Base, operation: dict):
    """Apply an operation via the websocket, like the web UI does."""
    with socketio.SimpleClient() as client:
        client.connect(f'{BASE_URL}/?dtable_uuid={base.uuid}', socketio_path='/api-gateway/socket.io')

        result = client.call('join-room', (base.uuid, base.token))
        assert result['status'] == 1, result

        result = client.call('update-dtable', (base.uuid, json.dumps(operation)))
        assert result['status'] == 1, result


@pytest.mark.xfail(
    reason="dtable-db updates the data of a cached column on modify_column_data, but not its kind: "
           "T() still treats the formula column as a number and returns ''",
)
def test_formula_result_type_change_updates_dependent_formula(base: Base):
    table_name = 'test_formula_result_type_change'
    create_table(base, table_name, [{'column_name': 'name', 'column_type': 'text'}])
    append_rows(base, table_name, [{'name': 'hello'}])

    type_column = _insert_formula_column(base, table_name, 'type', '1 + 2')
    _insert_formula_column(base, table_name, 'dependent', 'T({type})')

    # This read is required to reproduce the issue: it loads the columns into dtable-db's cache
    row = _get_only_row(base, table_name)
    assert row['type'] == 3
    assert row['dependent'] == ''

    # Change the formula so that its result type changes from number to string.
    # The web UI sends modify_column_data, which updateColumn does not support.
    table = _get_table(base, table_name)
    name_column = next(c for c in table['columns'] if c['name'] == 'name')
    _send_operation(base, {
        'op_type': 'modify_column_data',
        'table_id': table['_id'],
        'column_key': type_column['key'],
        'column_data': {
            'formula': '{name}',
            'operated_columns': [name_column['key']],
            'result_type': 'string',
        },
        'old_column_data': type_column['data'],
    })

    row = _get_only_row(base, table_name)
    assert row['type'] == 'hello'
    assert row['dependent'] == 'hello'


@pytest.mark.xfail(
    reason="updateColumn does not determine the result_type of the new formula (unlike insertColumn): "
           "it is missing from the column data and T() returns ''",
)
def test_updateColumn_formula_result_type_change(base: Base):
    table_name = 'test_updateColumn_formula_result_type'
    create_table(base, table_name, [{'column_name': 'name', 'column_type': 'text'}])
    append_rows(base, table_name, [{'name': 'hello'}])

    _insert_formula_column(base, table_name, 'type', '1 + 2')
    _insert_formula_column(base, table_name, 'dependent', 'T({type})')

    # Change the formula so that its result type changes from number to string
    body = {
        'op_type': 'modify_column_type',
        'table_name': table_name,
        'column': 'type',
        'new_column_type': 'formula',
        'column_data': {'formula': '{name}'},
    }
    case: Case = base_operations_schema.find_operation_by_id('updateColumn').Case(
        path_parameters={'base_uuid': base.uuid},
        headers={'Authorization': f'Bearer {base.token}'},
        body=body,
    )
    response = case.call()
    assert response.status_code == 200

    row = _get_only_row(base, table_name)
    assert row['type'] == 'hello'
    assert row['dependent'] == 'hello'


@pytest.mark.xfail(
    reason="createTable does not determine the result_type of formula columns (unlike insertColumn): "
           "it is missing from the column data and T() returns ''",
)
def test_createTable_formula_result_type(base: Base):
    table_name = 'test_createTable_formula_result_type'
    create_table(base, table_name, [
        {'column_name': 'name', 'column_type': 'text'},
        {'column_name': 'type', 'column_type': 'formula', 'column_data': {'formula': '{name}'}},
        {'column_name': 'dependent', 'column_type': 'formula', 'column_data': {'formula': 'T({type})'}},
    ])
    append_rows(base, table_name, [{'name': 'hello'}])

    row = _get_only_row(base, table_name)
    assert row['type'] == 'hello'
    assert row['dependent'] == 'hello'


@pytest.mark.xfail(reason="createTable accepts invalid formulas (unlike insertColumn) and creates a column that returns null")
def test_createTable_invalid_formula_returns_400(base: Base):
    # Plain requests since the spec does not document a 400 for createTable:
    # the conformance hook would reject the response once the server returns it
    response = requests.post(
        f'{BASE_URL}/api-gateway/api/v2/dtables/{base.uuid}/tables/',
        headers={'Authorization': f'Bearer {base.token}'},
        json={
            'table_name': 'test_createTable_invalid_formula',
            'columns': [
                {'column_name': 'name', 'column_type': 'text'},
                {'column_name': 'invalid', 'column_type': 'formula', 'column_data': {'formula': 'nonsense({nope}'}},
            ],
        },
    )

    assert response.status_code == 400


@pytest.mark.parametrize('name, date, formula, expected', [
    ('minus', '2024-04-01', '{date} - 1', '2024-03-31T00:00:00+01:00'),
    ('plus', '2024-10-27', '{date} + 1', '2024-10-28T00:00:00+01:00'),
    ('dateAdd-minus', '2024-04-01', "dateAdd({date}, -1, 'days')", '2024-03-31T00:00:00+01:00'),
    ('dateAdd-plus', '2024-10-27', "dateAdd({date}, 1, 'days')", '2024-10-28T00:00:00+01:00'),
], ids=['minus', 'plus', 'dateAdd-minus', 'dateAdd-plus'])
def test_formula_date_across_dst_change(base: Base, name: str, date: str, formula: str, expected: str):
    """
    Ensures that the API returns the correct value: adding/subtracting 1 means one calendar day, not 24 hours
    (in Europe/Berlin, 2024-03-31 only had 23 hours and 2024-10-27 had 25 hours).
    """
    table_name = f'test_formula_date_dst_{name}'
    create_table(base, table_name, [{'column_name': 'date', 'column_type': 'date', 'column_data': {'format': 'YYYY-MM-DD'}}])
    append_rows(base, table_name, [{'date': date}])
    _insert_formula_column(base, table_name, 'result', formula)

    row = _get_only_row(base, table_name)
    assert row['result'] == expected


@pytest.mark.xfail(
    raises=AssertionError,
    reason="Formulas return option IDs instead of names if a linked select column is used inside if()",
)
@pytest.mark.parametrize('column_name, expected', [
    ('single-select', ['option-1']),
    ('multiple-select', ['option-1', 'option-2']),
], ids=['single-select', 'multiple-select'])
def test_formula_if_with_linked_select_column(base: Base, column_name: str, expected: list[str]):
    table_name = f'test_formula_if_{column_name}'
    _create_linked_tables(base, table_name, linked_table_name=f'{table_name}_linked')
    _insert_formula_column(base, table_name, 'direct', f'{{link.{column_name}}}')
    _insert_formula_column(base, table_name, 'if', f'if(true(), {{link.{column_name}}})')

    row = _get_only_row(base, table_name)
    assert row['direct'] == expected
    # Works for lists (['option-1', 'option-2']) as well as text ('option-1, option-2')
    assert all(name in row['if'] for name in expected), row['if']
