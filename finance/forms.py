from django import forms
from django.utils import timezone


class FeeTransferForm(forms.Form):
    """A parent says they have paid school fees into the school's bank account."""
    child = forms.TypedChoiceField(label='Fees for', coerce=int)
    amount = forms.DecimalField(label='Amount paid (₦)', min_value=1, max_digits=12, decimal_places=2)
    paid_on = forms.DateField(label='Date of the transfer', widget=forms.DateInput(attrs={'type': 'date'}))
    payer_name = forms.CharField(label='Name on the account you paid from', max_length=120)
    reference = forms.CharField(label='Transfer reference or session ID', max_length=100, required=False,
                                help_text='On your bank app or SMS alert. It helps the school find the payment.')
    proof = forms.FileField(label='Receipt or screenshot (optional)', required=False,
                            help_text='A PDF or a photo, up to 10 MB.')

    def __init__(self, *args, children=(), **kwargs):
        super().__init__(*args, **kwargs)
        self.children = {c.pk: c for c in children}
        self.fields['child'].choices = [
            (c.pk, f'{c.full_name}' + (f' · {c.class_assigned.name}' if c.class_assigned_id else ''))
            for c in children]

    def clean_child(self):
        return self.children[self.cleaned_data['child']]

    def clean_payer_name(self):
        return ' '.join(self.cleaned_data['payer_name'].split())

    def clean_paid_on(self):
        day = self.cleaned_data['paid_on']
        if day > timezone.localdate():
            raise forms.ValidationError('The date cannot be in the future.')
        return day

    def clean_proof(self):
        upload = self.cleaned_data.get('proof')
        if upload:
            from users import records
            try:
                records.check_upload(upload)
            except records.RecordError as problem:
                raise forms.ValidationError(str(problem))
        return upload
