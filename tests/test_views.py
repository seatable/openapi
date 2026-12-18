import pytest
from conftest import Base, base_operations_schema
from schemathesis import Case
from syrupy.assertion import SnapshotAssertion
from syrupy.filters import props
from syrupy.matchers import path_type

from test_base_operations import create_table, append_rows
from test_formula_columns import _get_table


SIMPLE_COLUMNS = [
    {'column_name': 'text', 'column_type': 'text'},
    {'column_name': 'number', 'column_type': 'number'},
]

# Go dtable-server omits these properties
EXCLUDED_PROPS = props('colors', 'column_colors', 'custom_colors', 'formula_rows', 'groups', 'rows', 'summaries')


def test_listViews(base: Base, snapshot_json: SnapshotAssertion):
    table_name = 'test_listViews'
    create_table(base, table_name, SIMPLE_COLUMNS)

    path_parameters = {'base_uuid': base.uuid}
    query = {'table_name': table_name}
    headers = {'Authorization': f'Bearer {base.token}'}

    case: Case = base_operations_schema.find_operation_by_id('listViews') \
        .Case(path_parameters=path_parameters, query=query, headers=headers)
    response = case.call()

    assert response.status_code == 200

    data = response.json()
    assert 'views' in data
    assert len(data['views']) >= 1

    # Every new table has a "Default View"
    default_view = data['views'][0]
    assert default_view['name'] == 'Default View'

    matcher = path_type({
        r"views\..*\._id": (str,),
    }, regex=True)

    assert snapshot_json(exclude=EXCLUDED_PROPS, matcher=matcher) == data


def test_createView(base: Base, snapshot_json: SnapshotAssertion):
    table_name = 'test_createView'
    create_table(base, table_name, SIMPLE_COLUMNS)

    path_parameters = {'base_uuid': base.uuid}
    query = {'table_name': table_name}
    headers = {'Authorization': f'Bearer {base.token}'}
    body = {'name': 'My Custom View', 'type': 'table'}

    case: Case = base_operations_schema.find_operation_by_id('createView') \
        .Case(path_parameters=path_parameters, query=query, body=body, headers=headers)
    response = case.call()

    assert response.status_code == 200

    data = response.json()
    assert data['name'] == 'My Custom View'

    matcher = path_type({
        '_id': (str,),
    })

    assert snapshot_json(exclude=EXCLUDED_PROPS, matcher=matcher) == data


def test_createView_hidden_columns(base: Base):
    table_name = 'test_createView_hidden_columns'
    create_table(base, table_name, SIMPLE_COLUMNS)
    column_key = next(c['key'] for c in _get_table(base, table_name)['columns'] if c['name'] == 'number')

    path_parameters = {'base_uuid': base.uuid}
    query = {'table_name': table_name}
    headers = {'Authorization': f'Bearer {base.token}'}
    body = {'name': 'Hidden Columns View', 'type': 'table', 'hidden_columns': [column_key]}

    case: Case = base_operations_schema.find_operation_by_id('createView') \
        .Case(path_parameters=path_parameters, query=query, body=body, headers=headers)
    response = case.call()

    assert response.status_code == 200
    assert response.json()['hidden_columns'] == [column_key]


def test_getView(base: Base, snapshot_json: SnapshotAssertion):
    table_name = 'test_getView'
    create_table(base, table_name, SIMPLE_COLUMNS)

    path_parameters = {'base_uuid': base.uuid, 'view_name': 'Default View'}
    query = {'table_name': table_name}
    headers = {'Authorization': f'Bearer {base.token}'}

    case: Case = base_operations_schema.find_operation_by_id('getView') \
        .Case(path_parameters=path_parameters, query=query, headers=headers)
    response = case.call()

    assert response.status_code == 200

    data = response.json()
    assert data['name'] == 'Default View'

    matcher = path_type({
        '_id': (str,),
    })

    assert snapshot_json(exclude=EXCLUDED_PROPS, matcher=matcher) == data


def test_updateView(base: Base):
    table_name = 'test_updateView'
    create_table(base, table_name, SIMPLE_COLUMNS)
    append_rows(base, table_name, [{'text': 'a', 'number': 1}, {'text': 'b', 'number': 2}])

    headers = {'Authorization': f'Bearer {base.token}'}
    query = {'table_name': table_name}

    # Create a view first
    body = {'name': 'View To Update', 'type': 'table'}
    case: Case = base_operations_schema.find_operation_by_id('createView') \
        .Case(path_parameters={'base_uuid': base.uuid}, query=query, body=body, headers=headers)
    response = case.call()
    assert response.status_code == 200

    # Update the view: rename and add a sort
    path_parameters = {'base_uuid': base.uuid, 'view_name': 'View To Update'}
    body = {
        'name': 'Renamed View',
        'sorts': [{'column_name': 'number', 'sort_type': 'down'}],
    }
    case: Case = base_operations_schema.find_operation_by_id('updateView') \
        .Case(path_parameters=path_parameters, query=query, body=body, headers=headers)
    response = case.call()

    assert response.status_code == 200

    data = response.json()
    assert data['name'] == 'Renamed View'


def test_updateView_hidden_columns(base: Base):
    table_name = 'test_updateView_hidden_columns'
    create_table(base, table_name, SIMPLE_COLUMNS)
    column_key = next(c['key'] for c in _get_table(base, table_name)['columns'] if c['name'] == 'number')

    path_parameters = {'base_uuid': base.uuid, 'view_name': 'Default View'}
    query = {'table_name': table_name}
    headers = {'Authorization': f'Bearer {base.token}'}
    body = {'hidden_columns': [column_key]}

    case: Case = base_operations_schema.find_operation_by_id('updateView') \
        .Case(path_parameters=path_parameters, query=query, body=body, headers=headers)
    response = case.call()

    assert response.status_code == 200
    assert response.json()['hidden_columns'] == [column_key]

    case: Case = base_operations_schema.find_operation_by_id('getView') \
        .Case(path_parameters=path_parameters, query=query, headers=headers)
    response = case.call()

    assert response.status_code == 200
    assert response.json()['hidden_columns'] == [column_key]


def test_deleteView(base: Base):
    table_name = 'test_deleteView'
    create_table(base, table_name, SIMPLE_COLUMNS)

    headers = {'Authorization': f'Bearer {base.token}'}
    query = {'table_name': table_name}

    # Create a view to delete
    body = {'name': 'View To Delete', 'type': 'table'}
    case: Case = base_operations_schema.find_operation_by_id('createView') \
        .Case(path_parameters={'base_uuid': base.uuid}, query=query, body=body, headers=headers)
    response = case.call()
    assert response.status_code == 200

    # Delete it
    path_parameters = {'base_uuid': base.uuid, 'view_name': 'View To Delete'}
    case: Case = base_operations_schema.find_operation_by_id('deleteView') \
        .Case(path_parameters=path_parameters, query=query, headers=headers)
    response = case.call()

    assert response.status_code == 200

    # Verify it's gone
    path_parameters = {'base_uuid': base.uuid}
    case: Case = base_operations_schema.find_operation_by_id('listViews') \
        .Case(path_parameters=path_parameters, query=query, headers=headers)
    response = case.call()

    assert response.status_code == 200
    view_names = [v['name'] for v in response.json()['views']]
    assert 'View To Delete' not in view_names


def test_createView_duplicate_name_returns_400(base: Base):
    table_name = 'test_createView_duplicate'
    create_table(base, table_name, SIMPLE_COLUMNS)

    path_parameters = {'base_uuid': base.uuid}
    query = {'table_name': table_name}
    headers = {'Authorization': f'Bearer {base.token}'}
    body = {'name': 'Collision View', 'type': 'table'}

    # Create the view once
    case: Case = base_operations_schema.find_operation_by_id('createView') \
        .Case(path_parameters=path_parameters, query=query, body=body, headers=headers)
    response = case.call()
    assert response.status_code == 200

    # Creating a second view with the same name is rejected
    case = base_operations_schema.find_operation_by_id('createView') \
        .Case(path_parameters=path_parameters, query=query, body=body, headers=headers)
    response = case.call()

    assert response.status_code == 400
    # application/json is also enforced by the conformance hook against the documented 400
    assert response.headers['content-type'][0].startswith('application/json')


def test_updateView_rename_collision_returns_400(base: Base):
    table_name = 'test_updateView_collision'
    create_table(base, table_name, SIMPLE_COLUMNS)

    path_parameters = {'base_uuid': base.uuid}
    query = {'table_name': table_name}
    headers = {'Authorization': f'Bearer {base.token}'}

    # Create a second view (the table already has a "Default View")
    body = {'name': 'Second View', 'type': 'table'}
    case: Case = base_operations_schema.find_operation_by_id('createView') \
        .Case(path_parameters=path_parameters, query=query, body=body, headers=headers)
    response = case.call()
    assert response.status_code == 200

    # Renaming it to collide with the existing "Default View" is rejected
    rename_path = {'base_uuid': base.uuid, 'view_name': 'Second View'}
    rename_body = {'name': 'Default View'}
    case = base_operations_schema.find_operation_by_id('updateView') \
        .Case(path_parameters=rename_path, query=query, body=rename_body, headers=headers)
    response = case.call()

    assert response.status_code == 400
    assert response.headers['content-type'][0].startswith('application/json')
