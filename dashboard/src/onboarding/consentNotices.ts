import type { ConsentPurpose, LanguageCode } from "../api/types";

/**
 * PLACEHOLDER notice copy — not reviewed legal/clinical text, not the real DPDP
 * consent-notice wording (docs/architecture.md flags that as its own real work
 * item, in all three languages, with regulatory lead time). This exists only to
 * wire up "show the notice in the patient's language" end to end; it must be
 * replaced by content-service's versioned content library (Phase 2.2) before
 * any real patient sees it. `NOTICE_VERSION` marks every consent captured with
 * this copy as such, so it's traceable later.
 */
export const NOTICE_VERSION = "v1-placeholder";

export const CONSENT_NOTICES: Record<ConsentPurpose, Record<LanguageCode, string>> = {
  voice_contact: {
    en: "We will call you by phone to check in on your recovery and remind you about your care plan.",
    hi: "हम आपकी रिकवरी के बारे में जानने और आपकी केयर योजना याद दिलाने के लिए आपको फ़ोन पर कॉल करेंगे।",
    mr: "आम्ही तुमच्या रिकव्हरीबद्दल विचारण्यासाठी आणि केअर प्लॅनची आठवण करून देण्यासाठी तुम्हाला फोन करू.",
  },
  call_recording: {
    en: "Your calls with us will be recorded and stored securely, so your care team can review them.",
    hi: "आपके साथ हमारी कॉल रिकॉर्ड की जाएंगी और सुरक्षित रूप से रखी जाएंगी, ताकि आपकी केयर टीम उन्हें देख सके।",
    mr: "तुमच्याशी होणारे कॉल रेकॉर्ड केले जातील आणि सुरक्षितपणे साठवले जातील, जेणेकरून केअर टीम ते तपासू शकेल.",
  },
  data_processing: {
    en: "The information you share with us during calls will be used by your care team to look after your health.",
    hi: "कॉल के दौरान आप जो जानकारी हमें बताएंगे, उसका उपयोग आपकी केयर टीम आपके स्वास्थ्य की देखभाल के लिए करेगी।",
    mr: "कॉल दरम्यान तुम्ही दिलेली माहिती तुमच्या आरोग्याची काळजी घेण्यासाठी केअर टीमकडून वापरली जाईल.",
  },
  caregiver_disclosure: {
    en: "Selected updates about your care may be shared with the caregiver you name, for the categories you choose.",
    hi: "आपकी देखभाल से जुड़ी चुनी हुई जानकारी आपके बताए गए देखभाल करने वाले व्यक्ति के साथ, आपकी चुनी हुई श्रेणियों में साझा की जा सकती है।",
    mr: "तुमच्या काळजीबद्दलची निवडक माहिती, तुम्ही निवडलेल्या प्रकारांनुसार, तुम्ही सांगितलेल्या काळजीवाहकासोबत शेअर केली जाऊ शकते.",
  },
};
