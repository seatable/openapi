import pytest
from conftest import TeamAdmin, authentication_schema, team_admin_account_operations
from schemathesis import Case
from uuid import uuid4
from syrupy.assertion import SnapshotAssertion
from syrupy.matchers import path_type

TEAM_ADMIN_EMAIL = 'automated-testing-team-admin@seatable.io'


@pytest.mark.needs_large_license
def test_listTeamUsers(team: TeamAdmin, snapshot_json: SnapshotAssertion):
    headers = {'Authorization': f'Bearer {team.account_token}'}

    case: Case = team_admin_account_operations.find_operation_by_id('listTeamUsers').Case(
        path_parameters={'org_id': team.team_id},
    )
    response = case.call(headers=headers)

    assert response.status_code == 200

    data = response.json()
    assert [u['contact_email'] for u in data['user_list']] == [TEAM_ADMIN_EMAIL]

    matcher = path_type({
        r"user_list\..*\.email": (str,),
        r"user_list\..*\.id": (int,),
        r"user_list\..*\.name": (str,),
        r"user_list\..*\.workspace_id": (int,),
        r"user_list\..*\.ctime": (str,),
        r"user_list\..*\.last_login": (str, type(None)),
        r"user_list\..*\.avatar_url": (str,),
    }, regex=True)

    assert snapshot_json(matcher=matcher) == data


@pytest.mark.needs_large_license
def test_getTeamUser(team: TeamAdmin, snapshot_json: SnapshotAssertion):
    headers = {'Authorization': f'Bearer {team.account_token}'}
    path_parameters = {'org_id': team.team_id}

    # Get the admin's internal @auth.local user ID
    case: Case = team_admin_account_operations.find_operation_by_id('listTeamUsers').Case(
        path_parameters=path_parameters,
    )
    response = case.call(headers=headers)
    assert response.status_code == 200
    user_id = response.json()['user_list'][0]['email']

    case: Case = team_admin_account_operations.find_operation_by_id('getUser').Case(
        path_parameters={**path_parameters, 'user_id': user_id},
    )
    response = case.call(headers=headers)

    assert response.status_code == 200

    data = response.json()
    assert data['email'] == user_id
    assert data['contact_email'] == TEAM_ADMIN_EMAIL

    matcher = path_type({
        'email': (str,),
        'name': (str,),
        'avatar_url': (str,),
    })

    assert snapshot_json(matcher=matcher) == data


def _add_team_user(team: TeamAdmin, **extra) -> dict:
    headers = {'Authorization': f'Bearer {team.account_token}'}
    body = {
        'email': f'api-test-team-user-{uuid4().hex[:8]}@example.com',
        'name': 'Team Test User',
        'password': 'TestPassword123!',
        **extra,
    }
    case: Case = team_admin_account_operations.find_operation_by_id('addUser').Case(
        path_parameters={'org_id': team.team_id},
        body=body,
    )
    response = case.call(headers=headers)

    assert response.status_code == 200

    return response.json()


@pytest.mark.needs_large_license
def test_addUser_id_in_org_and_is_staff(team: TeamAdmin):
    headers = {'Authorization': f'Bearer {team.account_token}'}
    id_in_org = f'EMP-{uuid4().hex[:8]}'

    user = _add_team_user(team, id_in_org=id_in_org, is_staff=True)

    case: Case = team_admin_account_operations.find_operation_by_id('getUser').Case(
        path_parameters={'org_id': team.team_id, 'user_id': user['email']},
    )
    response = case.call(headers=headers)

    assert response.status_code == 200

    data = response.json()
    assert data['id_in_org'] == id_in_org
    assert data['is_org_admin'] is True


@pytest.mark.needs_large_license
@pytest.mark.xfail(
    reason="updateUser echoes the request's id_in_org in the response instead of the stored value, "
           "so it returns null when the request omits id_in_org",
)
def test_updateUser_password(team: TeamAdmin):
    headers = {'Authorization': f'Bearer {team.account_token}'}
    user = _add_team_user(team)
    new_password = 'NewPassword456!'

    case: Case = team_admin_account_operations.find_operation_by_id('updateUser').Case(
        path_parameters={'org_id': team.team_id, 'user_id': user['email']},
        body={'password': new_password},
    )
    response = case.call(headers=headers)

    assert response.status_code == 200

    # The user can log in with the new password
    case: Case = authentication_schema.find_operation_by_id('getAccountTokenfromUsername').Case(
        body={'username': user['contact_email'], 'password': new_password},
    )
    response = case.call()

    assert response.status_code == 200
