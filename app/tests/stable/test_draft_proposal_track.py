import pytest
from django.contrib.auth import get_user_model
from django_scopes import scope

from eventyay.base.models import Submission, SubmissionStates, Track
from eventyay.submission.forms import InfoForm


User = get_user_model()


@pytest.fixture
def speaker(db):
    return User.objects.create_user(
        email='draft-track-speaker@example.com',
        password='speakerpass123',
        fullname='Draft Track Speaker',
        locale='en',
    )


@pytest.fixture
def cfp_with_required_track(event):
    event.talks_published = True
    event.save(update_fields=['talks_published'])
    fields = dict(event.cfp.fields or {})
    fields['track'] = {'visibility': 'required', 'public': True}
    event.cfp.fields = fields
    event.cfp.save(update_fields=['fields'])
    return event


def make_track(event, name, color='#112233', position=0):
    with scope(event=event):
        return Track.objects.create(
            event=event,
            name=name,
            color=color,
            position=position,
        )


def make_submission(event, speaker, state=SubmissionStates.DRAFT, track=None, title='Draft Talk'):
    with scope(event=event):
        submission = Submission.all_objects.create(
            event=event,
            title=title,
            abstract='A short talk abstract.',
            submission_type=event.cfp.default_type,
            content_locale=event.locale,
            state=state,
            track=track,
        )
        submission.speakers.add(speaker)
    return submission


def edit_payload(event, *, action, track='', title='Draft Talk'):
    return {
        'title': title,
        'abstract': 'A short talk abstract.',
        'submission_type': event.cfp.default_type.pk,
        'content_locale': event.locale,
        'slot_count': 1,
        'track': track,
        'action': action,
        'resource-TOTAL_FORMS': '0',
        'resource-INITIAL_FORMS': '0',
        'resource-MIN_NUM_FORMS': '0',
        'resource-MAX_NUM_FORMS': '1000',
    }


@pytest.mark.django_db
def test_reopening_saved_draft_includes_track_field(client, cfp_with_required_track, speaker):
    event = cfp_with_required_track
    make_track(event, 'Track A', '#111111', position=0)
    make_track(event, 'Track B', '#222222', position=1)
    draft = make_submission(event, speaker, state=SubmissionStates.DRAFT)

    client.force_login(speaker)
    response = client.get(draft.urls.user_base)

    assert response.status_code == 200
    assert 'track' in response.context['form'].fields
    assert 'name="track"' in response.content.decode()


@pytest.mark.django_db
def test_saving_draft_with_blank_track_succeeds(client, cfp_with_required_track, speaker):
    event = cfp_with_required_track
    make_track(event, 'Track A', '#111111', position=0)
    make_track(event, 'Track B', '#222222', position=1)
    draft = make_submission(event, speaker, state=SubmissionStates.DRAFT)

    client.force_login(speaker)
    response = client.post(
        draft.urls.user_base,
        data=edit_payload(event, action='draft', track='', title='Updated Draft Title'),
    )

    assert response.status_code == 302
    with scope(event=event):
        draft.refresh_from_db()
        assert draft.state == SubmissionStates.DRAFT
        assert draft.track is None
        assert draft.title == 'Updated Draft Title'


@pytest.mark.django_db
def test_saving_draft_persists_and_updates_selected_track(client, cfp_with_required_track, speaker):
    event = cfp_with_required_track
    track_a = make_track(event, 'Track A', '#111111', position=0)
    track_b = make_track(event, 'Track B', '#222222', position=1)
    draft = make_submission(event, speaker, state=SubmissionStates.DRAFT)

    client.force_login(speaker)
    response = client.post(
        draft.urls.user_base,
        data=edit_payload(event, action='draft', track=track_a.pk),
    )

    assert response.status_code == 302
    with scope(event=event):
        draft.refresh_from_db()
        assert draft.state == SubmissionStates.DRAFT
        assert draft.track == track_a

    response = client.post(
        draft.urls.user_base,
        data=edit_payload(event, action='draft', track=track_b.pk),
    )

    assert response.status_code == 302
    with scope(event=event):
        draft.refresh_from_db()
        assert draft.state == SubmissionStates.DRAFT
        assert draft.track == track_b


@pytest.mark.django_db
def test_dedraft_enforces_required_track_validation(client, cfp_with_required_track, speaker):
    event = cfp_with_required_track
    make_track(event, 'Track A', '#111111', position=0)
    track_b = make_track(event, 'Track B', '#222222', position=1)
    draft = make_submission(event, speaker, state=SubmissionStates.DRAFT)

    client.force_login(speaker)
    invalid_response = client.post(
        draft.urls.user_base,
        data=edit_payload(event, action='dedraft', track=''),
    )

    assert invalid_response.status_code == 200
    assert 'track' in invalid_response.context['form'].errors
    with scope(event=event):
        draft.refresh_from_db()
        assert draft.state == SubmissionStates.DRAFT
        assert draft.track is None

    valid_response = client.post(
        draft.urls.user_base,
        data=edit_payload(event, action='dedraft', track=track_b.pk),
    )

    assert valid_response.status_code == 302
    with scope(event=event):
        draft.refresh_from_db()
        assert draft.state == SubmissionStates.SUBMITTED
        assert draft.track == track_b


@pytest.mark.django_db
@pytest.mark.parametrize(
    'state',
    [
        SubmissionStates.ACCEPTED,
        SubmissionStates.CONFIRMED,
        SubmissionStates.REJECTED,
        SubmissionStates.WITHDRAWN,
    ],
)
def test_non_editable_states_exclude_track_field(cfp_with_required_track, speaker, state):
    event = cfp_with_required_track
    make_track(event, 'Track A', '#111111', position=0)
    make_track(event, 'Track B', '#222222', position=1)
    submission = make_submission(event, speaker, state=state)

    with scope(event=event):
        form = InfoForm(event=event, instance=submission)

    assert 'track' not in form.fields


@pytest.mark.django_db
def test_single_required_track_auto_selects_on_draft(client, cfp_with_required_track, speaker):
    event = cfp_with_required_track
    only_track = make_track(event, 'Only Track', '#111111', position=0)
    draft = make_submission(event, speaker, state=SubmissionStates.DRAFT)

    with scope(event=event):
        form = InfoForm(event=event, instance=draft)

    assert 'track' not in form.fields
    assert form.default_values['track'] == only_track

    client.force_login(speaker)
    response = client.post(
        draft.urls.user_base,
        data=edit_payload(event, action='dedraft', track=''),
    )

    assert response.status_code == 302
    with scope(event=event):
        draft.refresh_from_db()
        assert draft.state == SubmissionStates.SUBMITTED
        assert draft.track == only_track
