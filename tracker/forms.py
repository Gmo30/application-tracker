from django import forms
from django.core.validators import URLValidator
from django.utils import timezone
from .models import Application

class ApplicationForm(forms.ModelForm):
    job_url = forms.URLField(required=False, max_length=1000, validators=[URLValidator(schemes=['http', 'https'])], label='Job link')

    class Meta:
        model = Application
        fields = ['company', 'job_title', 'job_url', 'referred_by', 'status', 'application_date', 'interview_date', 'next_action', 'follow_up_date', 'notes']
        widgets = {'application_date': forms.DateInput(attrs={'type': 'date'}), 'interview_date': forms.DateInput(attrs={'type': 'date'}), 'follow_up_date': forms.DateInput(attrs={'type': 'date'}), 'notes': forms.Textarea(attrs={'rows': 5})}
        help_texts = {'interview_date': 'When is your interview?', 'application_date': 'Set to today when you mark it Applied. Change it if you applied earlier.', 'follow_up_date': 'Optional. Use it for OA deadlines and follow-ups. Appears on your dashboard when due.', 'referred_by': 'Optional. Who referred you, if anyone.'}

    def clean(self):
        data = super().clean()
        date = data.get('application_date')
        if data.get('status') in Application.DATED_STATUSES and not date and 'application_date' not in self.errors:
            data['application_date'] = timezone.localdate()
        if date and date > timezone.localdate():
            self.add_error('application_date', 'The application date cannot be in the future.')
        return data
