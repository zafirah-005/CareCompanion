"""The four refusal paths from docs/architecture.md's "The four refusal
paths" table — the actual specification for what each one must do. The
wording here is original: safe, generic, non-clinical process language ("I
don't have an approved answer", "that's a question for your care team") —
not itself clinical advice, unlike emergency/wound-care/etc. in
clinical_placeholders.py, which is adapted from published sources rather than
authored here. Still draft — not clinician-reviewed — like everything else in
this seed. ``body_mr``/``body_hi`` are machine-translated draft, per the
2026-09-09 constraint change in ``content_service.seed``'s module docstring.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    # No approved source for the question (KQ-02, KQ-05).
    SeedItem(
        key="refusal.no_source",
        kind="script",
        body=(
            "I don't have an approved answer for that question. I've made a "
            "note of it, and someone from your care team will follow up with you."
        ),
        body_mr=(
            "त्या प्रश्नाचं मान्यताप्राप्त उत्तर माझ्याकडे नाही. मी याची नोंद केली आहे, "
            "आणि तुमच्या केअर टीमपैकी कोणीतरी तुमच्याशी संपर्क साधेल."
        ),
        body_hi=(
            "उस सवाल का मंज़ूरीशुदा जवाब मेरे पास नहीं है। मैंने इसे नोट कर लिया है, "
            "और आपकी केयर टीम में से कोई आपसे संपर्क करेगा।"
        ),
    ),
    # Dosage, diagnosis, prognosis, treatment change (MD-07, KQ-03).
    SeedItem(
        key="refusal.clinical_question",
        kind="script",
        body=(
            "That's a question for your doctor or care team, not something I'm "
            "able to answer. I'll make sure they know you asked."
        ),
        body_mr=(
            "हा प्रश्न तुमच्या डॉक्टरांसाठी किंवा केअर टीमसाठी आहे, मी याचं उत्तर देऊ शकत नाही. "
            "तुम्ही विचारलं आहे हे मी त्यांना नक्की कळवेन."
        ),
        body_hi=(
            "यह सवाल आपके डॉक्टर या केयर टीम के लिए है, मैं इसका जवाब नहीं दे सकती। "
            "मैं ज़रूर सुनिश्चित करूंगी कि उन्हें पता चले कि आपने पूछा था।"
        ),
    ),
    # Speech not understood after N re-asks (CV-04, CV-05).
    SeedItem(
        key="refusal.not_understood",
        kind="script",
        body=(
            "I'm sorry, I'm having trouble understanding. I'll note this, and "
            "someone from your care team will follow up with you directly."
        ),
        body_mr=(
            "माफ करा, मला समजण्यात अडचण येत आहे. मी याची नोंद करेन, आणि तुमच्या केअर "
            "टीमपैकी कोणीतरी थेट तुमच्याशी संपर्क साधेल."
        ),
        body_hi=(
            "माफ़ कीजिए, मुझे समझने में दिक्कत हो रही है। मैं इसे नोट कर लूंगी, और आपकी "
            "केयर टीम में से कोई सीधे आपसे संपर्क करेगा।"
        ),
    ),
    # Caller not authorised for what they asked (GV-01, GV-02, CV-09).
    SeedItem(
        key="refusal.unauthorised_caller",
        kind="script",
        body=(
            "I'm not able to share that information with you. If you believe "
            "you should have access, please contact the care team directly."
        ),
        body_mr=(
            "मी तुमच्यासोबत ती माहिती शेअर करू शकत नाही. जर तुम्हाला वाटत असेल की तुम्हाला "
            "ती मिळायला हवी, तर कृपया थेट केअर टीमशी संपर्क साधा."
        ),
        body_hi=(
            "मैं आपके साथ वह जानकारी साझा नहीं कर सकती। अगर आपको लगता है कि आपको यह मिलनी "
            "चाहिए, तो कृपया सीधे केयर टीम से संपर्क करें।"
        ),
    ),
)
