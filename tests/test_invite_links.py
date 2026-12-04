from conftest import Base, Secret, user_account_operations
from schemathesis import Case
from syrupy.assertion import SnapshotAssertion
from syrupy.matchers import path_type


def _headers(account_token: Secret) -> dict:
    return {'Authorization': f'Bearer {account_token.value}'}


def _create_invite_link(base: Base, account_token: Secret, **fields):
    body = {'workspace_id': base.workspace_id, 'table_name': base.name, **fields}
    case: Case = user_account_operations.find_operation_by_id('createInviteLink').Case(body=body)
    return case.call(headers=_headers(account_token))


def _delete_invite_link(account_token: Secret, token: str):
    case: Case = user_account_operations.find_operation_by_id('deleteInviteLink') \
        .Case(path_parameters={'invite_link_token': token})
    response = case.call(headers=_headers(account_token))
    assert response.status_code == 200


def test_createInviteLink(base: Base, account_token: Secret, snapshot_json: SnapshotAssertion):
    response = _create_invite_link(
        base, account_token,
        permission='r', password='12345678', expire_days=7, description='Link for external partners',
    )

    assert response.status_code == 200
    data = response.json()
    _delete_invite_link(account_token, data['token'])

    assert data['dtable'] == base.name
    assert data['workspace_id'] == base.workspace_id
    assert data['link'].endswith(f'/dtable/links/{data["token"]}')

    matcher = path_type({
        r'(username|token|link|dtable_id|workspace_id|expire_date|ctime)': (str, int),
    }, regex=True)

    assert snapshot_json(matcher=matcher) == data


def test_createInviteLink_defaults(base: Base, account_token: Secret):
    """Without password, expire_days and description."""
    response = _create_invite_link(base, account_token, permission='rw')

    assert response.status_code == 200
    data = response.json()
    _delete_invite_link(account_token, data['token'])

    assert data['permission'] == 'rw'
    assert data['has_password'] is False
    assert data['expire_date'] == ''
    assert data['description'] == ''


def test_createInviteLink_missing_permission(base: Base, account_token: Secret):
    response = _create_invite_link(base, account_token)

    assert response.status_code == 400
    assert response.json()['error_msg'] == 'Permission invalid'


def test_createInviteLink_invalid_permission(base: Base, account_token: Secret):
    response = _create_invite_link(base, account_token, permission='admin')

    assert response.status_code == 400
    assert response.json()['error_msg'] == 'Permission invalid'


def test_createInviteLink_unknown_custom_permission(base: Base, account_token: Secret):
    response = _create_invite_link(base, account_token, permission='c-999999')

    assert response.status_code == 404
    assert response.json()['error_msg'] == 'Share permission not found.'


def test_createInviteLink_password_too_short(base: Base, account_token: Secret):
    response = _create_invite_link(base, account_token, permission='r', password='1234567')

    assert response.status_code == 400
    assert response.json()['error_msg'] == 'Password is too short.'


def test_createInviteLink_unknown_base(base: Base, account_token: Secret):
    body = {'workspace_id': base.workspace_id, 'table_name': 'does-not-exist', 'permission': 'r'}
    case: Case = user_account_operations.find_operation_by_id('createInviteLink').Case(body=body)
    response = case.call(headers=_headers(account_token))

    assert response.status_code == 404
