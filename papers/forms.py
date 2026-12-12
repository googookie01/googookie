from django import forms

BOARDS = [
    "CBSE", "ICSE / ISC (CISCE)", "NCERT", "Maharashtra State Board", "Karnataka State Board",
    "Tamil Nadu State Board", "Kerala State Board", "Gujarat State Board",
    "UP Board", "Bihar Board", "West Bengal Board", "Rajasthan Board",
    "Telangana State Board", "Andhra Pradesh State Board", "Punjab Board",
    "Madhya Pradesh Board", "Haryana Board", "Odisha Board",
]
STREAMS = [
    ("", "— Select stream —"),
    ("Science – PCM (Physics, Chemistry, Maths)", "Science – PCM"),
    ("Science – PCB (Physics, Chemistry, Biology)", "Science – PCB"),
    ("Science – PCMB (Physics, Chemistry, Maths, Biology)", "Science – PCMB"),
    ("Commerce", "Commerce"),
    ("Arts / Humanities", "Arts / Humanities"),
]
DIFFICULTY = [("easy", "Easy"), ("medium", "Medium"), ("hard", "Hard"), ("mixed", "Mixed")]


class PaperForm(forms.Form):
    student_class = forms.TypedChoiceField(
        label="Class", coerce=int,
        choices=[(i, f"Class {i}") for i in range(1, 13)],
    )
    stream = forms.ChoiceField(label="Stream (Class 11 & 12)", choices=STREAMS, required=False)
    board = forms.CharField(label="Board", max_length=60,
                            widget=forms.TextInput(attrs={"list": "boards", "placeholder": "e.g. CBSE"}))
    subject = forms.CharField(max_length=60, widget=forms.TextInput(attrs={"placeholder": "e.g. Physics"}))
    chapter = forms.CharField(label="Chapter name / number", max_length=120,
                              widget=forms.TextInput(attrs={"placeholder": "e.g. Chapter 3 – Current Electricity"}))
    total_marks = forms.IntegerField(min_value=5, max_value=100, initial=30)
    difficulty = forms.ChoiceField(choices=DIFFICULTY, initial="mixed")
    language = forms.CharField(max_length=30, initial="English")
    extra = forms.CharField(
        required=False, label="Extra info (optional)",
        widget=forms.Textarea(attrs={"rows": 2, "placeholder": "Topics to focus on, textbook name, question types..."}),
    )
    website = forms.CharField(required=False, widget=forms.HiddenInput)  # honeypot against bots

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, f in self.fields.items():
            if name == "website":
                continue
            if isinstance(f.widget, forms.Select):
                f.widget.attrs["class"] = "form-select form-select-lg"
            elif name == "extra":
                f.widget.attrs["class"] = "form-control"
            else:
                f.widget.attrs["class"] = "form-control form-control-lg"

    def clean_website(self):
        if self.cleaned_data.get("website"):
            raise forms.ValidationError("Bot detected.")
        return ""

    def clean(self):
        data = super().clean()
        cls = data.get("student_class")
        if cls and cls >= 11:
            if not data.get("stream"):
                self.add_error("stream", "Please choose a stream for Class 11 / 12.")
        else:
            data["stream"] = ""
        return data
