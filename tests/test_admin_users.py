import pytest
from io import BytesIO
from conftest import Secret, system_admin_account_operations
from openpyxl import Workbook
from schemathesis import Case
from uuid import uuid4

pytestmark = pytest.mark.needs_large_license


def test_admin_user_lifecycle(system_admin_account_token: Secret):
    """Tests addNewUser, updateUser, deleteUser."""
    headers = {'Authorization': f'Bearer {system_admin_account_token.value}'}

    # 1. Create user
    body = {
        'email': 'api-test-user@example.com',
        'password': 'TestPassword123!',
        'name': 'API Test User',
        'is_staff': False,
        'is_active': True,
    }
    case: Case = system_admin_account_operations.find_operation_by_id('addNewUser') \
        .Case(body=body)
    response = case.call(headers=headers)

    assert response.status_code == 200

    data = response.json()
    user_id = data['email']  # internal xxx@auth.local format
    assert data['name'] == 'API Test User'
    assert data['contact_email'] == 'api-test-user@example.com'
    assert data['is_active'] is True

    try:
        # 2. Update user
        path_parameters = {'user_id': user_id}
        body = {'name': 'Updated Test User', 'is_active': False}
        case: Case = system_admin_account_operations.find_operation_by_id('updateUser') \
            .Case(path_parameters=path_parameters, body=body)
        response = case.call(headers=headers)

        assert response.status_code == 200

        data = response.json()
        assert data['name'] == 'Updated Test User'
        assert data['is_active'] is False

    finally:
        # 3. Delete user (always clean up)
        path_parameters = {'user_id': user_id}
        case: Case = system_admin_account_operations.find_operation_by_id('deleteUser') \
            .Case(path_parameters=path_parameters)
        response = case.call(headers=headers)

        assert response.status_code == 200
        assert response.json()['success'] is True


def test_addNewUser_login_id_and_id_in_org(system_admin_account_token: Secret):
    """addNewUser stores login_id and id_in_org; updateUser clears login_id with an empty string."""
    headers = {'Authorization': f'Bearer {system_admin_account_token.value}'}
    suffix = uuid4().hex[:8]

    body = {
        'email': f'api-test-ids-{suffix}@example.com',
        'password': 'TestPassword123!',
        'login_id': f'login-{suffix}',
        'id_in_org': f'EMP-{suffix}',
    }
    case: Case = system_admin_account_operations.find_operation_by_id('addNewUser') \
        .Case(body=body)
    response = case.call(headers=headers)

    assert response.status_code == 200

    data = response.json()
    user_id = data['email']
    assert data['login_id'] == f'login-{suffix}'
    assert data['id_in_org'] == f'EMP-{suffix}'

    try:
        path_parameters = {'user_id': user_id}
        case: Case = system_admin_account_operations.find_operation_by_id('getUser') \
            .Case(path_parameters=path_parameters)
        response = case.call(headers=headers)

        assert response.status_code == 200

        data = response.json()
        assert data['login_id'] == f'login-{suffix}'
        assert data['id_in_org'] == f'EMP-{suffix}'

        case: Case = system_admin_account_operations.find_operation_by_id('updateUser') \
            .Case(path_parameters=path_parameters, body={'login_id': ''})
        response = case.call(headers=headers)

        assert response.status_code == 200
        assert response.json()['login_id'] == ''

    finally:
        case: Case = system_admin_account_operations.find_operation_by_id('deleteUser') \
            .Case(path_parameters={'user_id': user_id})
        response = case.call(headers=headers)

        assert response.status_code == 200


def _build_xlsx(rows: list[list[str]]) -> bytes:
    workbook = Workbook()
    for row in rows:
        workbook.active.append(row)
    buf = BytesIO()
    workbook.save(buf)
    return buf.getvalue()


def test_importUsers(system_admin_account_token: Secret):
    """importUsers reads the optional Is staff, Is active and Login ID columns."""
    headers = {'Authorization': f'Bearer {system_admin_account_token.value}'}
    suffix = uuid4().hex[:8]
    email = f'api-test-import-{suffix}@example.com'

    xlsx = _build_xlsx([
        ['Contact email', 'Password', 'ID', 'Name', 'Role', 'Space Quota', 'Row Quota',
         'Is staff', 'Is active', 'Login ID'],
        [email, 'TestPassword123!', f'EMP-{suffix}', 'Imported User', 'default', '1024', '5000',
         'True', 'False', f'login-{suffix}'],
    ])
    case: Case = system_admin_account_operations.find_operation_by_id('importUsers').Case()
    response = case.call(
        headers=headers,
        files={'file': ('users.xlsx', xlsx, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')},
    )

    assert response.status_code == 200

    data = response.json()
    assert data['failed'] == []
    assert len(data['success']) == 1
    user = data['success'][0]

    try:
        assert user['contact_email'] == email
        assert user['name'] == 'Imported User'
        assert user['id_in_org'] == f'EMP-{suffix}'
        assert user['login_id'] == f'login-{suffix}'
        assert user['is_staff'] is True
        assert user['is_active'] is False

    finally:
        case: Case = system_admin_account_operations.find_operation_by_id('deleteUser') \
            .Case(path_parameters={'user_id': user['email']})
        response = case.call(headers=headers)

        assert response.status_code == 200
