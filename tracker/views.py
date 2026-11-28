from datetime import timedelta
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q, F
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_http_methods
from .forms import ApplicationForm
from .job_link import fetch_posting
from .models import Application

@require_http_methods(['GET', 'POST'])
def signup(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    form = UserCreationForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        user = form.save()
        login(request, user)
        messages.success(request, 'Welcome! Add your first application to get started.')
        return redirect('dashboard')
    return render(request, 'registration/signup.html', {'form': form})

@login_required
def dashboard(request):
    apps = request.user.applications.all()
    today = timezone.localdate()
    active = apps.exclude(status__in=['rejected', 'withdrawn'])
    counts = {row['status']: row['count'] for row in apps.values('status').annotate(count=Count('id'))}
    sent = sum(n for status, n in counts.items() if status != 'saved')
    responses = sum(counts.get(status, 0) for status in ['assessment', 'interviewing', 'offer', 'rejected'])
    week_start = today - timedelta(days=today.weekday())
    return render(request, 'tracker/dashboard.html', {
        'status_counts': [(value, label, counts.get(value, 0)) for value, label in Application.Status.choices],
        'total': apps.count(), 'interviews': counts.get('interviewing', 0), 'offers': counts.get('offer', 0),
        'overdue': active.filter(follow_up_date__lt=today).count(),
        'followups': active.filter(follow_up_date__lte=today + timedelta(days=7)).order_by('follow_up_date', 'pk')[:12],
        'recent': apps[:5], 'today': today, 'sent': sent, 'responses': responses, 'response_rate': round(100 * responses / sent) if sent else None, 'sent_this_week': apps.filter(application_date__gte=week_start).count(), 'snooze_days': SNOOZE_DAYS, 'status_choices': Application.Status.choices,
    })

@login_required
def application_list(request):
    apps = request.user.applications.all()
    query = request.GET.get('q', '').strip()[:200]
    status = request.GET.get('status', '')
    sort = request.GET.get('sort', 'updated')
    if query:
        apps = apps.filter(Q(company__icontains=query) | Q(job_title__icontains=query))
    if status in Application.Status.values:
        apps = apps.filter(status=status)
    else:
        status = ''
    if sort == 'followup':
        apps = apps.order_by(F('follow_up_date').asc(nulls_last=True), '-updated_at')
    else:
        sort = 'updated'
    page = Paginator(apps, 20).get_page(request.GET.get('page'))
    params = request.GET.copy()
    params.pop('page', None)
    return render(request, 'tracker/application_list.html', {'page_obj': page, 'q': query, 'status': status, 'sort': sort, 'statuses': Application.Status.choices, 'status_choices': Application.Status.choices, 'querystring': params.urlencode()})

@login_required
def board(request):
    apps = request.user.applications.all()
    columns = [(value, label, [a for a in apps if a.status == value]) for value, label in Application.Status.choices]
    return render(request, 'tracker/board.html', {'columns': columns, 'status_choices': Application.Status.choices})

@login_required
def application_detail(request, pk):
    application = get_object_or_404(Application, pk=pk, user=request.user)
    return render(request, 'tracker/application_detail.html', {'application': application})

def _valid_job_url(url):
    try:
        ApplicationForm.base_fields['job_url'].clean(url)
    except ValidationError:
        return False
    return True

@login_required
@require_http_methods(['GET', 'POST'])
def application_form(request, pk=None):
    application = get_object_or_404(Application, pk=pk, user=request.user) if pk else None
    initial = {}
    pasted = request.GET.get('url', '').strip()[:1000]
    if request.method == 'GET' and not application and pasted:
        if _valid_job_url(pasted):
            initial = {'job_url': pasted, **{k: v for k, v in fetch_posting(pasted).items() if v}}
            if 'job_title' in initial or 'company' in initial:
                messages.info(request, 'We filled in what we could find. Check the details before saving.')
            else:
                messages.info(request, 'We couldn’t read that page. Add the company and title yourself.')
        else:
            messages.error(request, 'Enter a valid http or https job link.')
    form = ApplicationForm(request.POST if request.method == 'POST' else None, instance=application, initial=initial)
    if request.method == 'POST' and form.is_valid():
        application = form.save(commit=False)
        application.user = request.user
        application.save()
        messages.success(request, 'Application saved.')
        return redirect('application_detail', pk=application.pk)
    return render(request, 'tracker/application_form.html', {'form': form, 'application': application})

@login_required
@require_http_methods(['GET', 'POST'])
def application_delete(request, pk):
    application = get_object_or_404(Application, pk=pk, user=request.user)
    if request.method == 'POST':
        application.delete()
        messages.success(request, 'Application deleted.')
        return redirect('application_list')
    return render(request, 'tracker/application_confirm_delete.html', {'application': application})

def _redirect_back(request, default='application_list'):
    target = request.POST.get('next', '')
    if url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return redirect(target)
    return redirect(default)

@login_required
@require_http_methods(['POST'])
def application_status(request, pk):
    application = get_object_or_404(Application, pk=pk, user=request.user)
    status = request.POST.get('status', '')
    if status in Application.Status.values:
        application.status = status
        if status in Application.DATED_STATUSES and not application.application_date:
            application.application_date = timezone.localdate()
        application.save()
        if status == Application.Status.INTERVIEWING and not application.interview_date:
            messages.info(request, f'{application.company} moved to Interviewing. When is the interview?')
            return redirect(reverse('application_edit', args=[application.pk]) + '#id_interview_date')
        messages.success(request, f'{application.company} moved to {application.get_status_display()}.')
    return _redirect_back(request)

@login_required
@require_http_methods(['POST'])
def followup_done(request, pk):
    application = get_object_or_404(Application, pk=pk, user=request.user)
    application.follow_up_date = None
    application.next_action = ''
    application.save()
    messages.success(request, f'Marked the next step for {application.company} as done.')
    return _redirect_back(request, 'dashboard')

SNOOZE_DAYS = [1, 3, 7]

@login_required
@require_http_methods(['POST'])
def followup_snooze(request, pk):
    application = get_object_or_404(Application, pk=pk, user=request.user)
    try:
        days = int(request.POST.get('days', ''))
    except ValueError:
        days = None
    if days in SNOOZE_DAYS:
        application.follow_up_date = timezone.localdate() + timedelta(days=days)
        application.save()
        messages.success(request, f'Snoozed {application.company} until {application.follow_up_date:%b} {application.follow_up_date.day}.')
    return _redirect_back(request, 'dashboard')
