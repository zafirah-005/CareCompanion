"""Check-in call closings.

Same source as greetings.py: CDC's plain-language style guidance
(cdc.gov/ccindex/everydaywords, cdc.gov/other/plainwriting.html). Draft — not
clinician-reviewed.
"""

from __future__ import annotations

from content_service.seed import SeedItem

ITEMS: tuple[SeedItem, ...] = (
    SeedItem(
        key="checkin.closing",
        kind="script",
        body="Thank you for talking with me today. Take care, and we will call again soon.",
        body_mr="आज माझ्याशी बोलल्याबद्दल धन्यवाद. काळजी घ्या, आम्ही लवकरच पुन्हा कॉल करू.",
        body_hi="आज मुझसे बात करने के लिए धन्यवाद। अपना ख्याल रखें, हम जल्द ही फिर से कॉल करेंगे।",
    ),
    # 4.3: spoken once, on the one call that ends a completed programme —
    # never on an ordinary check-in.
    SeedItem(
        key="programme.closing",
        kind="script",
        body=(
            "Your care programme with us is now complete. We will not be calling you "
            "for daily check-ins anymore. Thank you for talking with us, and take care."
        ),
        body_mr=(
            "आमच्यासोबतचा तुमचा काळजी कार्यक्रम आता पूर्ण झाला आहे. आम्ही आता तुम्हाला "
            "दररोज कॉल करणार नाही. आमच्याशी बोलल्याबद्दल धन्यवाद, काळजी घ्या."
        ),
        body_hi=(
            "हमारे साथ आपका केयर प्रोग्राम अब पूरा हो गया है। अब हम आपको रोज़ाना कॉल "
            "नहीं करेंगे। हमसे बात करने के लिए धन्यवाद, अपना ख्याल रखें।"
        ),
    ),
)
