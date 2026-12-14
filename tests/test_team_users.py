import pytest
from conftest import TeamAdmin, team_admin_account_operations
from schemathesis import Case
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
