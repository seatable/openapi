"""Tests for the base/table import endpoints (Import & Export group).

These go through schemathesis ``Case`` like the rest of the suite, so the
``after_call`` hook validates every response against the OpenAPI schema. The
multipart file part itself is passed via ``case.call(files=..., data=...)``
(forwarded to ``requests``): schemathesis's own multipart serializer never emits
a filename, but these endpoints read ``request.FILES`` and reject a file part
without one (``{"error_msg": "file invalid."}``).

Bases created by the import-to-base endpoints are made inside the shared ``base``
fixture's workspace and registered with ``cleanup_bases`` so they are deleted
before the module's group teardown (a group with remaining bases cannot be
deleted).
"""

import csv
import io
from datetime import datetime

import openpyxl
import pytest
from conftest import Base, Secret, base_operations_schema, user_account_operations
from schemathesis import Case

from test_base_operations import create_table, append_rows


NAME_NUMBER_COLUMNS = [
    {'column_name': 'Name', 'column_type': 'text'},
    {'column_name': 'Number', 'column_type': 'number'},
]

# Header row matches NAME_NUMBER_COLUMNS
NAME_NUMBER_ROWS = [['Name', 'Number'], ['Alice', 1], ['Bob', 2]]


def _create_file(name: str, file_format: str, rows: list[list]) -> tuple[str, bytes, str]:
    """Create a CSV/XLSX file, returned as (filename, content, content type) for ``case.call(files=...)``."""
    if file_format == 'csv':
        text = io.StringIO()
        csv.writer(text).writerows(rows)
        return f'{name}.csv', text.getvalue().encode(), 'text/csv'

    workbook = openpyxl.Workbook()
    workbook.active.title = name
    for row in rows:
        workbook.active.append(row)
    content = io.BytesIO()
    workbook.save(content)
    return f'{name}.xlsx', content.getvalue(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


@pytest.fixture
def cleanup_bases(base: Base, account_token: Secret):
    """Delete bases created during a test before the module's group teardown runs
    (a group with remaining bases cannot be deleted). Register a base name before
    creating it; cleanup is best-effort."""
    names: list[str] = []
    yield names
    for name in names:
        case: Case = user_account_operations.find_operation_by_id('deleteBase').Case(
            path_parameters={'workspace_id': base.workspace_id},
            body={'name': name},
        )
        case.call(headers={'Authorization': f'Bearer {account_token.value}'})


def _list_rows(base: Base, table_name: str) -> list[dict]:
    """Read a table's rows back once (keyed by column name)."""
    case: Case = base_operations_schema.find_operation_by_id('listRows').Case(
        path_parameters={'base_uuid': base.uuid},
        query={'table_name': table_name, 'convert_keys': True},
        headers={'Authorization': f'Bearer {base.token}'},
    )
    response = case.call()
    assert response.status_code == 200
    return response.json()['rows']


@pytest.mark.parametrize('file_format', ['csv', 'xlsx'])
def test_importBasefromFile(base: Base, account_token: Secret, cleanup_bases: list[str], file_format: str):
    """Create a new base by uploading a CSV/XLSX file."""
    base_name = f'test_importBasefromFile_{file_format}'
    cleanup_bases.append(base_name)
    case: Case = user_account_operations.find_operation_by_id('importBasefromFile').Case(
        path_parameters={'workspace_id': base.workspace_id},
        headers={'Authorization': f'Bearer {account_token.value}'},
    )
    response = case.call(files={'dtable': _create_file(base_name, file_format, NAME_NUMBER_ROWS)})

    assert response.status_code == 200
    assert response.json()['success'] is True


def test_importBasefromDTableFile(base: Base, account_token: Secret, cleanup_bases: list[str]):
    """Create a new base by uploading a .dtable file (obtained by exporting a base)."""
    cleanup_bases.append('test_importBasefromDTableFile')
    headers = {'Authorization': f'Bearer {account_token.value}'}

    # Export the shared base to get a valid .dtable file to import
    export_case: Case = user_account_operations.find_operation_by_id('exportBase').Case(
        path_parameters={'workspace_id': base.workspace_id},
        query={'dtable_name': base.name},
        headers=headers,
    )
    exported = export_case.call()
    assert exported.status_code == 200

    case: Case = user_account_operations.find_operation_by_id('importBasefromDTableFile').Case(
        path_parameters={'workspace_id': base.workspace_id},
        headers=headers,
    )
    response = case.call(
        files={'dtable': ('test_importBasefromDTableFile.dtable', exported.content, 'application/x-zip-compressed')},
    )

    assert response.status_code == 200
    data = response.json()
    assert isinstance(data['task_id'], str)
    assert data['table']['name'] == 'test_importBasefromDTableFile'


def _import_table(base: Base, account_token: Secret, table_name: str, file_format: str, rows: list[list]):
    """Import a CSV/XLSX file as a new table in an existing base."""
    case: Case = user_account_operations.find_operation_by_id('importTableFromFile').Case(
        path_parameters={'workspace_id': base.workspace_id},
        headers={'Authorization': f'Bearer {account_token.value}'},
    )
    response = case.call(
        data={'dtable_uuid': base.uuid},
        files={'file': _create_file(table_name, file_format, rows)},
    )

    assert response.status_code == 200
    assert response.json()['success'] is True


@pytest.mark.parametrize('file_format', ['csv', 'xlsx'])
def test_importTableFromFile(base: Base, account_token: Secret, file_format: str):
    # The new table is named after the uploaded file (CSV) or the sheet (XLSX)
    table_name = f'test_importTableFromFile_{file_format}'
    _import_table(base, account_token, table_name, file_format, NAME_NUMBER_ROWS)

    rows = _list_rows(base, table_name)
    assert {r['Name'] for r in rows} == {'Alice', 'Bob'}


def _append_to_table(base: Base, account_token: Secret, table_name: str, file_format: str, rows: list[list]):
    """Append rows from a CSV/XLSX file to an existing table."""
    case: Case = user_account_operations.find_operation_by_id('appendToTableFromFile').Case(
        path_parameters={'workspace_id': base.workspace_id},
        headers={'Authorization': f'Bearer {account_token.value}'},
    )
    response = case.call(
        data={'dtable_uuid': base.uuid, 'table_name': table_name},
        files={'file': _create_file('append', file_format, rows)},
    )

    assert response.status_code == 200
    assert response.json()['success'] is True


@pytest.mark.parametrize('file_format', ['csv', 'xlsx'])
def test_appendToTableFromFile(base: Base, account_token: Secret, file_format: str):
    table_name = f'test_appendToTableFromFile_{file_format}'
    create_table(base, table_name, NAME_NUMBER_COLUMNS)
    _append_to_table(base, account_token, table_name, file_format, NAME_NUMBER_ROWS)

    rows = _list_rows(base, table_name)
    assert {r['Name'] for r in rows} == {'Alice', 'Bob'}


@pytest.mark.parametrize('file_format', ['csv', 'xlsx'])
def test_updateFromFile(base: Base, account_token: Secret, file_format: str):
    """Update matched rows and insert unmatched rows from a CSV/XLSX file."""
    table_name = f'test_updateFromFile_{file_format}'
    create_table(base, table_name, NAME_NUMBER_COLUMNS)
    append_rows(base, table_name, [{'Name': 'Alice', 'Number': 1}])

    # Alice matches the existing row (updated to 99); Charlie is new (inserted)
    file = _create_file('update', file_format, [['Name', 'Number'], ['Alice', 99], ['Charlie', 3]])
    case: Case = user_account_operations.find_operation_by_id('updateFromFile').Case(
        path_parameters={'workspace_id': base.workspace_id},
        headers={'Authorization': f'Bearer {account_token.value}'},
    )
    response = case.call(
        data={'dtable_uuid': base.uuid, 'table_name': table_name, 'selected_columns': 'Name'},
        files={'file': file},
    )

    assert response.status_code == 200
    assert response.json()['success'] is True

    rows = {r['Name']: r['Number'] for r in _list_rows(base, table_name)}
    assert rows['Alice'] == 99
    assert rows['Charlie'] == 3


def _get_column_types(base: Base, table_name: str) -> dict[str, str]:
    case: Case = base_operations_schema.find_operation_by_id('listColumns').Case(
        path_parameters={'base_uuid': base.uuid},
        query={'table_name': table_name},
        headers={'Authorization': f'Bearer {base.token}'},
    )
    response = case.call()
    assert response.status_code == 200
    return {c['name']: c['type'] for c in response.json()['columns']}


@pytest.mark.parametrize('file_format, date, expected_types, expected_zero, expected_date', [
    # CSV files do not contain type information: numbers and dates are imported as text
    ('csv', '2018-11-14', {'City': 'text', 'Code': 'text', 'Zero': 'text', 'Date': 'text'}, '0', '2018-11-14'),
    ('xlsx', datetime(2018, 11, 14), {'City': 'text', 'Code': 'text', 'Zero': 'number', 'Date': 'date'},
     0, '2018-11-14T00:00:00+01:00'),
], ids=['csv', 'xlsx'])
def test_importTableFromFile_values(
    base: Base, account_token: Secret, file_format: str, date, expected_types: dict, expected_zero, expected_date: str,
):
    """Leading zeros/apostrophes, special characters, 0 and dates must not get lost or changed."""
    table_name = f'test_import_values_{file_format}'
    _import_table(base, account_token, table_name, file_format, [
        ['City', 'Code', 'Zero', 'Date'],
        ["'s-Hertogenbosch", '03', 0, date],
        ['Zürich', '01', 0, date],
    ])

    assert _get_column_types(base, table_name) == expected_types
    rows = [{name: row[name] for name in expected_types} for row in _list_rows(base, table_name)]
    assert rows == [
        {'City': "'s-Hertogenbosch", 'Code': '03', 'Zero': expected_zero, 'Date': expected_date},
        {'City': 'Zürich', 'Code': '01', 'Zero': expected_zero, 'Date': expected_date},
    ]


@pytest.mark.parametrize('file_format', ['csv', 'xlsx'])
def test_importTableFromFile_dot_in_header(base: Base, account_token: Secret, file_format: str):
    """Column names cannot contain dots, so they are replaced with underscores."""
    table_name = f'test_import_dot_{file_format}'
    _import_table(base, account_token, table_name, file_format, [['Name', 'a.b'], ['Alice', 'value']])

    rows = _list_rows(base, table_name)
    assert [r['a_b'] for r in rows] == ['value']


@pytest.mark.xfail(
    raises=AssertionError,
    reason="appendToTableFromFile does not replace dots in headers with underscores (unlike importTableFromFile): "
           "the values are silently dropped",
)
@pytest.mark.parametrize('file_format', ['csv', 'xlsx'])
def test_appendToTableFromFile_dot_in_header(base: Base, account_token: Secret, file_format: str):
    """Appending the same file to a table created via import must fill the same columns."""
    table_name = f'test_append_dot_{file_format}'
    file_rows = [['Name', 'a.b'], ['Alice', 'value']]
    _import_table(base, account_token, table_name, file_format, file_rows)
    _append_to_table(base, account_token, table_name, file_format, file_rows)

    rows = _list_rows(base, table_name)
    assert [(r['Name'], r['a_b']) for r in rows] == [('Alice', 'value'), ('Alice', 'value')]


EMPTY_ROWS = [['Name', 'Number'], ['Alice', 1], [None, None], ['Bob', 2], [None, None]]


def test_importTableFromFile_skips_empty_rows(base: Base, account_token: Secret):
    table_name = 'test_import_empty_rows'
    _import_table(base, account_token, table_name, 'xlsx', EMPTY_ROWS)
    assert [r['Name'] for r in _list_rows(base, table_name)] == ['Alice', 'Bob']


@pytest.mark.xfail(raises=AssertionError, reason="appendToTableFromFile creates a blank row for every empty row in an XLSX file")
def test_appendToTableFromFile_skips_empty_rows(base: Base, account_token: Secret):
    table_name = 'test_append_empty_rows'
    create_table(base, table_name, NAME_NUMBER_COLUMNS)
    _append_to_table(base, account_token, table_name, 'xlsx', EMPTY_ROWS)
    assert [r['Name'] for r in _list_rows(base, table_name)] == ['Alice', 'Bob']
