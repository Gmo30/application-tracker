from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from unittest import mock
from . import job_link
from .models import Application

@override_settings(STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'}, 'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class TrackerTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('alice', password='test-long-pass-472!')
        cls.other = get_user_model().objects.create_user('bob', password='test-long-pass-921!')

    def setUp(self):
        self.client.force_login(self.user)

    def make_application(self, **kwargs):
        data = {'user': self.user, 'company': 'Example', 'job_title': 'Engineer'}
        data.update(kwargs)
        return Application.objects.create(**data)

    def test_login_required(self):
        self.client.logout()
        for route in ['dashboard', 'application_list', 'application_create']:
            self.assertRedirects(self.client.get(reverse(route)), f'/accounts/login/?next={reverse(route)}')

    def test_signup_and_logout(self):
        self.client.logout()
        response = self.client.post(reverse('signup'), {'username': 'new-user', 'password1': 'unique-long-password-274!', 'password2': 'unique-long-password-274!'})
        self.assertRedirects(response, reverse('dashboard'))
        self.assertTrue(get_user_model().objects.filter(username='new-user').exists())
        self.assertEqual(self.client.get(reverse('logout')).status_code, 405)
        self.assertRedirects(self.client.post(reverse('logout')), reverse('login'))

    def test_create_update_delete_lifecycle(self):
        response = self.client.post(reverse('application_create'), {'company': 'Acme', 'job_title': 'Developer', 'status': 'saved', 'user': self.other.pk})
        app = Application.objects.get(company='Acme')
        self.assertEqual(app.user, self.user)
        self.assertRedirects(response, reverse('application_detail', args=[app.pk]))
        response = self.client.post(reverse('application_edit', args=[app.pk]), {'company': 'Acme', 'job_title': 'Developer', 'status': 'applied', 'application_date': timezone.localdate().isoformat(), 'notes': 'Sent application'})
        self.assertEqual(response.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, 'applied')
        self.assertEqual(app.notes, 'Sent application')
        self.assertEqual(self.client.get(reverse('application_delete', args=[app.pk])).status_code, 200)
        self.assertTrue(Application.objects.filter(pk=app.pk).exists())
        self.assertRedirects(self.client.post(reverse('application_delete', args=[app.pk])), reverse('application_list'))
        self.assertFalse(Application.objects.filter(pk=app.pk).exists())

    def test_other_user_records_are_inaccessible(self):
        app = self.make_application(user=self.other, company='PrivateCompanySecret')
        for route in ['application_detail', 'application_edit', 'application_delete']:
            url = reverse(route, args=[app.pk])
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, {'company': 'Stolen', 'job_title': 'Changed', 'status': 'saved'}).status_code, 404)
        self.assertNotContains(self.client.get(reverse('application_list')), 'PrivateCompanySecret')
        self.assertEqual(self.client.get(reverse('dashboard')).context['total'], 0)
        app.refresh_from_db()
        self.assertEqual(app.company, 'PrivateCompanySecret')

    def test_validation(self):
        for data in [
            {'company': '', 'job_title': 'Engineer', 'status': 'saved'},
            {'company': 'Acme', 'job_title': 'Engineer', 'status': 'saved', 'job_url': 'javascript:alert(1)'},
            {'company': 'Acme', 'job_title': 'Engineer', 'status': 'applied', 'application_date': (timezone.localdate() + timedelta(days=1)).isoformat()},
        ]:
            response = self.client.post(reverse('application_create'), data)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
        self.assertEqual(Application.objects.count(), 0)

    def test_search_filter_sort(self):
        first = self.make_application(company='Acme', status='applied', follow_up_date=timezone.localdate())
        self.make_application(company='Other', status='saved')
        response = self.client.get(reverse('application_list'), {'q': 'ACME', 'status': 'applied'})
        self.assertEqual(list(response.context['page_obj']), [first])
        response = self.client.get(reverse('application_list'), {'sort': 'followup'})
        self.assertEqual(list(response.context['page_obj'])[0], first)

    def test_dashboard_followups(self):
        today = timezone.localdate()
        overdue = self.make_application(status='applied', follow_up_date=today - timedelta(days=1))
        due_today = self.make_application(follow_up_date=today)
        self.make_application(status='rejected', follow_up_date=today - timedelta(days=2))
        self.make_application(status='withdrawn', follow_up_date=today - timedelta(days=3))
        self.make_application(follow_up_date=today + timedelta(days=8))
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.context['total'], 5)
        self.assertEqual(response.context['overdue'], 1)
        self.assertEqual(list(response.context['followups']), [overdue, due_today])

    def test_notes_are_escaped(self):
        app = self.make_application(notes='<script>alert(1)</script>')
        response = self.client.get(reverse('application_detail', args=[app.pk]))
        self.assertNotContains(response, '<script>alert(1)</script>')
        self.assertContains(response, '&lt;script&gt;')

    def test_csrf_is_required(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse('application_create'), {'company': 'Acme', 'job_title': 'Engineer', 'status': 'saved'}).status_code, 403)

    def test_pagination_preserves_query(self):
        Application.objects.bulk_create([Application(user=self.user, company='Acme', job_title=f'Engineer {i}') for i in range(22)])
        response = self.client.get(reverse('application_list'), {'q': 'Acme', 'status': 'saved', 'page': 2})
        self.assertEqual(len(response.context['page_obj']), 2)
        self.assertIn('q=Acme', response.context['querystring'])
        self.assertNotIn('page=', response.context['querystring'])

    def test_inline_status_change(self):
        app = self.make_application()
        list_url = reverse('application_list') + '?status=saved'
        response = self.client.post(reverse('application_status', args=[app.pk]), {'status': 'applied', 'next': list_url})
        self.assertRedirects(response, list_url)
        app.refresh_from_db()
        self.assertEqual(app.status, 'applied')
        self.assertEqual(app.application_date, timezone.localdate())
        self.client.post(reverse('application_status', args=[app.pk]), {'status': 'bogus'})
        app.refresh_from_db()
        self.assertEqual(app.status, 'applied')
        response = self.client.post(reverse('application_status', args=[app.pk]), {'status': 'saved', 'next': 'https://evil.example/'})
        self.assertRedirects(response, reverse('application_list'))
        self.assertEqual(self.client.get(reverse('application_status', args=[app.pk])).status_code, 405)
        other = self.make_application(user=self.other)
        self.assertEqual(self.client.post(reverse('application_status', args=[other.pk]), {'status': 'offer'}).status_code, 404)
        self.assertContains(self.client.get(reverse('application_list')), 'name="status" class="badge')

    def test_board_groups_by_status(self):
        applied = self.make_application(status='applied', application_date=timezone.localdate(), company='BoardCo')
        self.make_application(user=self.other, company='HiddenCo')
        response = self.client.get(reverse('board'))
        columns = {value: cards for value, label, cards in response.context['columns']}
        self.assertEqual(columns['applied'], [applied])
        self.assertEqual(columns['saved'], [])
        self.assertNotContains(response, 'HiddenCo')

    def test_followup_done(self):
        app = self.make_application(next_action='Online assessment', follow_up_date=timezone.localdate() - timedelta(days=30))
        self.assertContains(self.client.get(reverse('dashboard')), reverse('followup_done', args=[app.pk]))
        self.assertRedirects(self.client.post(reverse('followup_done', args=[app.pk])), reverse('dashboard'))
        app.refresh_from_db()
        self.assertIsNone(app.follow_up_date)
        self.assertEqual(app.next_action, '')
        other = self.make_application(user=self.other, follow_up_date=timezone.localdate())
        self.assertEqual(self.client.post(reverse('followup_done', args=[other.pk])).status_code, 404)

    def test_followup_snooze(self):
        today = timezone.localdate()
        app = self.make_application(follow_up_date=today - timedelta(days=30))
        self.assertRedirects(self.client.post(reverse('followup_snooze', args=[app.pk]), {'days': '3'}), reverse('dashboard'))
        app.refresh_from_db()
        self.assertEqual(app.follow_up_date, today + timedelta(days=3))
        for bad in ['', '500', 'x']:
            self.client.post(reverse('followup_snooze', args=[app.pk]), {'days': bad})
            app.refresh_from_db()
            self.assertEqual(app.follow_up_date, today + timedelta(days=3))

    def test_parse_posting(self):
        self.assertEqual(job_link.parse_posting('<title>Job Application for Software Engineer Intern at Stripe</title>', 'https://boards.greenhouse.io/stripe/jobs/1'), {'company': 'Stripe', 'job_title': 'Software Engineer Intern'})
        self.assertEqual(job_link.parse_posting('<meta property="og:title" content="Acme - Backend Intern"><meta property="og:site_name" content="Acme">', 'https://example.com/j'), {'company': 'Acme', 'job_title': 'Backend Intern'})
        self.assertEqual(job_link.parse_posting('<title>New Grad SWE</title>', 'https://jobs.lever.co/palantir/abc'), {'company': 'Palantir', 'job_title': 'New Grad SWE'})
        self.assertEqual(job_link.company_from_url('https://ibm.wd1.myworkdayjobs.com/en-US/x'), 'Ibm')

    def test_fetch_posting_blocks_private_hosts(self):
        with mock.patch('urllib.request.OpenerDirector.open') as opened:
            for url in ['http://127.0.0.1/admin', 'http://localhost:8000/', 'http://169.254.169.254/latest', 'file:///etc/passwd']:
                self.assertEqual(job_link.fetch_posting(url), {'company': '', 'job_title': ''})
            opened.assert_not_called()

    def test_create_form_prefills_from_link(self):
        url = 'https://jobs.lever.co/acme/123'
        with mock.patch('tracker.views.fetch_posting', return_value={'company': 'Acme', 'job_title': 'SWE Intern'}) as fetched:
            response = self.client.get(reverse('application_create'), {'url': url})
        fetched.assert_called_once_with(url)
        self.assertEqual(response.context['form'].initial, {'job_url': url, 'company': 'Acme', 'job_title': 'SWE Intern'})
        with mock.patch('tracker.views.fetch_posting') as fetched:
            response = self.client.get(reverse('application_create'), {'url': 'javascript:alert(1)'})
        fetched.assert_not_called()
        self.assertEqual(Application.objects.count(), 0)

    def test_application_date_defaults_to_today(self):
        self.client.post(reverse('application_create'), {'company': 'Acme', 'job_title': 'Engineer', 'status': 'applied'})
        self.assertEqual(Application.objects.get(company='Acme').application_date, timezone.localdate())
        self.client.post(reverse('application_create'), {'company': 'Saved Co', 'job_title': 'Engineer', 'status': 'saved'})
        self.assertIsNone(Application.objects.get(company='Saved Co').application_date)

    def test_moving_to_interviewing_asks_for_interview_date(self):
        app = self.make_application(status='applied', application_date=timezone.localdate())
        response = self.client.post(reverse('application_status', args=[app.pk]), {'status': 'interviewing'})
        self.assertRedirects(response, reverse('application_edit', args=[app.pk]) + '#id_interview_date', fetch_redirect_response=False)
        app.refresh_from_db()
        self.assertEqual(app.status, 'interviewing')
        app.interview_date = timezone.localdate() + timedelta(days=4)
        app.save()
        self.client.post(reverse('application_status', args=[app.pk]), {'status': 'applied'})
        response = self.client.post(reverse('application_status', args=[app.pk]), {'status': 'interviewing'})
        self.assertRedirects(response, reverse('application_list'))
        self.assertContains(self.client.get(reverse('application_detail', args=[app.pk])), 'Interview')

    def test_assessment_status_and_referral(self):
        self.client.post(reverse('application_create'), {'company': 'IBM', 'job_title': 'SWE Intern', 'status': 'assessment', 'referred_by': 'Jamie (alum)', 'follow_up_date': timezone.localdate().isoformat()})
        app = Application.objects.get(company='IBM')
        self.assertEqual((app.status, app.application_date), ('assessment', timezone.localdate()))
        detail = self.client.get(reverse('application_detail', args=[app.pk]))
        self.assertContains(detail, 'Online assessment')
        self.assertContains(detail, 'Jamie (alum)')
        self.assertEqual(self.client.get(reverse('dashboard')).context['responses'], 1)

    def test_dashboard_insights(self):
        today = timezone.localdate()
        self.make_application(status='applied', application_date=today)
        self.make_application(status='interviewing', application_date=today - timedelta(days=30))
        self.make_application(status='rejected', application_date=today - timedelta(days=30))
        self.make_application(status='saved')
        context = self.client.get(reverse('dashboard')).context
        self.assertEqual((context['sent'], context['responses'], context['response_rate'], context['sent_this_week']), (3, 2, 67, 1))
        Application.objects.all().delete()
        self.assertIsNone(self.client.get(reverse('dashboard')).context['response_rate'])
