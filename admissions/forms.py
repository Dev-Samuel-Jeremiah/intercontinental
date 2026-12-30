from django import forms

from tenants.forms import TenantScopedFormMixin
from users.models import Class

from .models import AdmissionSettings, Application


YES_NO = [('', '—'), ('yes', 'Yes'), ('no', 'No')]
RELIGIONS = [('', '—'), ('Islam', 'Islam'), ('Christianity', 'Christianity'), ('Traditional', 'Traditional'),
             ('Other', 'Other')]


def _states():
    from users.models import NIGERIAN_STATES
    return [('', '—')] + [(s, s) for s in NIGERIAN_STATES] + [('Outside Nigeria', 'Outside Nigeria')]


def _phone_ok(value, label):
    digits = ''.join(ch for ch in (value or '') if ch.isdigit())
    if value and len(digits) < 10:
        raise forms.ValidationError(f'Enter a complete {label}.')
    return (value or '').strip()


class ApplicationForm(TenantScopedFormMixin, forms.ModelForm):
    """The public form a parent fills in — the school's admission form, online (sections A, B and Part II)."""

    religion = forms.ChoiceField(choices=RELIGIONS, required=False, label="Child's religion")
    state_of_origin = forms.ChoiceField(choices=(), required=False, label='State of origin')
    has_ailment = forms.ChoiceField(choices=YES_NO, label='Does your child suffer any ailment or allergies?')
    takes_medication = forms.ChoiceField(choices=YES_NO, label='Does your child take any medication?')
    accept = forms.BooleanField(required=True, label='I have read and accept the declaration and the rules above.',
                                error_messages={'required': 'Please read and accept the declaration and the rules.'})

    class Meta:
        model = Application
        fields = [
            'full_name', 'gender', 'date_of_birth', 'class_wanted', 'religion', 'nationality', 'state_of_origin',
            'languages', 'last_class', 'previous_school', 'previous_schools', 'passport',
            'ailment_details', 'medication_details',
            'father_name', 'father_occupation', 'father_address', 'father_email', 'father_phone',
            'mother_name', 'mother_occupation', 'mother_address', 'mother_email', 'mother_phone',
            'emergency_phone',
            'parent_name', 'relationship', 'parent_phone', 'parent_email', 'address', 'source', 'source_detail',
        ]
        widgets = {
            'date_of_birth': forms.DateInput(attrs={'type': 'date'}),
            'address': forms.Textarea(attrs={'rows': 2}),
            'previous_schools': forms.Textarea(attrs={'rows': 3, 'placeholder': 'One per line, e.g.\nBright Stars Nursery, 2019 – 2022\nGreen Field Primary, 2022 – 2025'}),
            'source_detail': forms.TextInput(attrs={'placeholder': 'Optional — who or where?'}),
            'class_wanted': forms.TextInput(attrs={'placeholder': 'e.g. JSS 1, Primary 3, Nursery 2', 'maxlength': 80,
                                                   'autocomplete': 'off'}),
            'languages': forms.TextInput(attrs={'placeholder': 'e.g. English, Hausa, Arabic'}),
            'last_class': forms.TextInput(attrs={'placeholder': 'e.g. Primary 5'}),
            'ailment_details': forms.TextInput(attrs={'placeholder': 'Which ailment or allergy?'}),
            'medication_details': forms.TextInput(attrs={'placeholder': 'Which medication, and how often?'}),
            'parent_phone': forms.TextInput(attrs={'type': 'tel', 'inputmode': 'tel', 'placeholder': '0803 123 4567'}),
            'father_phone': forms.TextInput(attrs={'type': 'tel', 'inputmode': 'tel', 'placeholder': '0803 123 4567'}),
            'mother_phone': forms.TextInput(attrs={'type': 'tel', 'inputmode': 'tel', 'placeholder': '0803 123 4567'}),
            'emergency_phone': forms.TextInput(attrs={'type': 'tel', 'inputmode': 'tel', 'placeholder': '0803 123 4567'}),
        }
        labels = {
            'full_name': "Child's full name (as it should appear on certificates)",
            'gender': 'Sex',
            'class_wanted': 'Class applying for',
            'previous_school': 'Last school attended',
            'passport': 'Passport photograph',
            'father_name': "Father's name", 'father_address': "Father's address", 'father_email': "Father's email",
            'father_phone': "Father's phone",
            'mother_name': "Mother's name", 'mother_address': "Mother's address", 'mother_email': "Mother's email",
            'mother_phone': "Mother's phone",
            'parent_name': 'Name of person making this application',
            'relationship': 'Legal relationship to the child',
            'parent_phone': 'Phone number of the person applying',
            'parent_email': 'Email address of the person applying',
            'address': 'Home address',
            'source': 'How did you hear about us?',
            'source_detail': 'Any detail',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['state_of_origin'].choices = _states()
        for name in ('class_wanted', 'parent_name', 'parent_phone', 'emergency_phone', 'relationship',
                     'date_of_birth', 'gender', 'address'):
            self.fields[name].required = True
        for name, field in self.fields.items():
            if name != 'accept':
                field.widget.attrs.setdefault('class', 'f-input')
            if field.required and name != 'accept':
                field.widget.attrs['required'] = 'required'

    def clean_class_wanted(self):
        text = ' '.join((self.cleaned_data.get('class_wanted') or '').split())
        if not text:
            raise forms.ValidationError('Write the class you are applying for.')
        return text[:80]

    def clean_parent_phone(self):
        phone = (self.cleaned_data.get('parent_phone') or '').strip()
        digits = ''.join(ch for ch in phone if ch.isdigit())
        if len(digits) < 10:
            raise forms.ValidationError('Enter a complete phone number so the school can reach you.')
        return phone

    def clean_father_phone(self):
        return _phone_ok(self.cleaned_data.get('father_phone'), "phone number for the father")

    def clean_mother_phone(self):
        return _phone_ok(self.cleaned_data.get('mother_phone'), "phone number for the mother")

    def clean_emergency_phone(self):
        value = _phone_ok(self.cleaned_data.get('emergency_phone'), 'emergency phone number')
        if not value:
            raise forms.ValidationError('Give a phone number the school can call in an emergency.')
        return value

    def clean(self):
        data = super().clean()
        for flag, detail, what in (('has_ailment', 'ailment_details', 'the ailment or allergy'),
                                   ('takes_medication', 'medication_details', 'the medication')):
            if data.get(flag) == 'yes' and not (data.get(detail) or '').strip():
                self.add_error(detail, f'You answered Yes — please say what {what} is.')
        if not ((data.get('father_name') or '').strip() or (data.get('mother_name') or '').strip()):
            self.add_error('father_name', "Give the father's or the mother's details (or both).")
        return data

    def save(self, commit=True):
        from django.utils import timezone
        application = super().save(commit=False)
        from .services import match_class                    # the school's class when the words match one
        application.applying_for = match_class(application.class_wanted)
        application.has_ailment = {'yes': True, 'no': False}.get(self.cleaned_data.get('has_ailment'))
        application.takes_medication = {'yes': True, 'no': False}.get(self.cleaned_data.get('takes_medication'))
        if not application.has_ailment:
            application.ailment_details = ''
        if not application.takes_medication:
            application.medication_details = ''
        application.religion = self.cleaned_data.get('religion') or ''
        application.state_of_origin = self.cleaned_data.get('state_of_origin') or ''
        application.declared_at = timezone.now()
        application.declared_by = application.parent_name
        if commit:
            application.save()
        return application


class DecisionForm(forms.ModelForm):
    """Staff-side scoring and notes."""

    class Meta:
        model = Application
        fields = ['exam_score', 'interview_score', 'offer_expires_on', 'decision_note',
                  'applying_for']
        widgets = {
            'offer_expires_on': forms.DateInput(attrs={'type': 'date'}),
            'decision_note': forms.Textarea(attrs={'rows': 3}),
        }


class AdmissionSettingsForm(TenantScopedFormMixin, forms.ModelForm):
    class Meta:
        model = AdmissionSettings
        fields = ['applications_open', 'session', 'application_fee', 'number_format',
                  'number_prefix', 'next_number', 'require_documents', 'instructions',
                  'declaration_text', 'rules_text', 'fee_not_refundable',
                  'bank_name', 'account_name', 'account_number', 'transfer_note']
        widgets = {'instructions': forms.Textarea(attrs={'rows': 3}),
                   'account_number': forms.TextInput(attrs={'inputmode': 'numeric', 'maxlength': 10,
                                                            'placeholder': '10 digits', 'autocomplete': 'off'}),
                   'bank_name': forms.TextInput(attrs={'placeholder': 'e.g. Zenith Bank'}),
                   'account_name': forms.TextInput(attrs={'placeholder': 'As on the account'}),
                   'declaration_text': forms.Textarea(attrs={'rows': 6}),
                   'rules_text': forms.Textarea(attrs={'rows': 10})}
        labels = {
            'applications_open': 'Accept applications now',
            'session': 'Applicants are applying for',
            'application_fee': 'Application fee (₦)',
            'number_format': 'Admission number format',
            'number_prefix': 'Prefix',
            'next_number': 'Next number',
            'require_documents': 'Require at least one document',
            'instructions': 'Notes shown on the form',
            'declaration_text': 'Declaration the parent accepts',
            'rules_text': 'Part II — rules the parent accepts (one per line)',
            'fee_not_refundable': 'Say the registration fee is not refundable',
            'bank_name': 'Bank',
            'account_name': 'Account name',
            'account_number': 'Account number',
            'transfer_note': 'Note for parents (optional)',
        }
        help_texts = {'transfer_note': 'For example: "Use the reference number as the narration."'}

    def clean_account_number(self):
        digits = ''.join(ch for ch in (self.cleaned_data.get('account_number') or '') if ch.isdigit())
        if digits and len(digits) != 10:
            raise forms.ValidationError('A Nigerian account number has 10 digits.')
        return digits

    def clean(self):
        data = super().clean()
        bank = [data.get('bank_name'), data.get('account_name'), data.get('account_number')]
        if any(bank) and not all(bank):
            raise forms.ValidationError('Fill in the bank, the account name and the account number together '
                                        '(or leave all three empty to stop taking transfers).')
        return data


class TransferClaimForm(forms.Form):
    """The parent says they have paid the application fee into the school's account."""
    transfer_payer = forms.CharField(label='Name on the account you paid from', max_length=160)
    transfer_amount = forms.DecimalField(label='Amount paid (₦)', min_value=1, max_digits=10, decimal_places=2)
    transfer_date = forms.DateField(label='Date of the transfer', widget=forms.DateInput(attrs={'type': 'date'}))
    transfer_reference = forms.CharField(label='Transfer reference or session ID', max_length=80, required=False,
                                         help_text='On your bank app or SMS alert. It helps the school find the payment.')
    transfer_proof = forms.FileField(label='Receipt or screenshot (optional)', required=False,
                                     help_text='A PDF or a photo, up to 10 MB.')

    def clean_transfer_payer(self):
        return ' '.join(self.cleaned_data['transfer_payer'].split())

    def clean_transfer_date(self):
        from django.utils import timezone
        day = self.cleaned_data['transfer_date']
        if day > timezone.localdate():
            raise forms.ValidationError('The date cannot be in the future.')
        return day

    def clean_transfer_proof(self):
        upload = self.cleaned_data.get('transfer_proof')
        if upload:
            from users import records
            try:
                records.check_upload(upload)
            except records.RecordError as problem:
                raise forms.ValidationError(str(problem))
        return upload
