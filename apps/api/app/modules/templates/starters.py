"""First templates for the universal level (L5), so every clinic has something to send while the pool grows.

They are ordinary templates: they go through the automatic checks and wait for the clinic's approval like any other.
Greetings match what `service._finish` swaps for the clinic's own greeting word.
"""


def _t(purpose: str, language: str, channel: str, body: str, subject: str | None = None) -> dict:
    return {"purpose": purpose, "language": language, "channel": channel, "subject": subject, "body": body}


STARTERS = [
    # ---- reactivation: has not come for a while ----
    _t("reactivation", "en", "sms", "Hi {first_name}, it has been {time_since_visit} since your last visit to {clinic_name}. "
       "Would you like to book your next one? {booking_link}"),
    _t("reactivation", "en", "sms", "Hi {first_name}, we would love to see you again at {clinic_name}. "
       "Reply to this message and we will find a time that suits you."),
    _t("reactivation", "fr", "sms", "Bonjour {first_name}, votre dernière visite chez {clinic_name} remonte à {time_since_visit}. "
       "Souhaitez-vous réserver un rendez-vous ? {booking_link}"),
    _t("reactivation", "fr", "sms", "Bonjour {first_name}, nous serions ravis de vous revoir chez {clinic_name}. "
       "Répondez à ce message et nous trouverons un moment qui vous convient."),
    _t("reactivation", "en", "email", "Hi {first_name},\n\nIt has been {time_since_visit} since your last visit, and the team at "
       "{clinic_name} would be happy to welcome you back.\n\nYou can choose a time that suits you here: {booking_link}",
       "It would be lovely to see you again"),
    _t("reactivation", "en", "email", "Hi {first_name},\n\nWe were thinking about you at {clinic_name} and wanted to check in.\n\n"
       "If you would like to come by, reply to this email and tell us which day works for you. We will take care of the rest.",
       "A quick hello from {clinic_name}"),
    _t("reactivation", "fr", "email", "Bonjour {first_name},\n\nVotre dernière visite remonte à {time_since_visit} et l'équipe de "
       "{clinic_name} serait ravie de vous accueillir à nouveau.\n\nVous pouvez choisir le moment qui vous convient ici : {booking_link}",
       "Nous serions ravis de vous revoir"),
    _t("reactivation", "fr", "email", "Bonjour {first_name},\n\nNous avons pensé à vous chez {clinic_name} et voulions prendre de vos "
       "nouvelles.\n\nSi vous souhaitez revenir, répondez à cet e-mail en nous indiquant le jour qui vous convient. "
       "Nous nous occupons du reste.", "Des nouvelles de {clinic_name}"),
    # ---- thanks: a day or so after a visit ----
    _t("thanks", "en", "sms", "Hi {first_name}, thank you for your visit to {clinic_name}. If you have any question after your "
       "{treatment_name}, reply to this message and the team will help you."),
    _t("thanks", "fr", "sms", "Bonjour {first_name}, merci pour votre visite chez {clinic_name}. Si vous avez une question après votre "
       "{treatment_name}, répondez à ce message et l'équipe vous aidera."),
    _t("thanks", "en", "email", "Hi {first_name},\n\nThank you for your visit to {clinic_name}. It was a pleasure to welcome you.\n\n"
       "If you have any question after your {treatment_name}, reply to this email and the team will help you.",
       "Thank you for your visit"),
    _t("thanks", "fr", "email", "Bonjour {first_name},\n\nMerci pour votre visite chez {clinic_name}. Ce fut un plaisir de vous "
       "accueillir.\n\nSi vous avez une question après votre {treatment_name}, répondez à cet e-mail et l'équipe vous aidera.",
       "Merci pour votre visite"),
    # ---- reminder: the next session is coming due ----
    _t("reminder", "en", "sms", "Hi {first_name}, it will soon be time for your next {treatment_name} at {clinic_name}. "
       "Reply to this message and we will find a time for you."),
    _t("reminder", "fr", "sms", "Bonjour {first_name}, il sera bientôt temps de prévoir votre prochain rendez-vous chez {clinic_name}. "
       "Répondez à ce message et nous vous trouverons un créneau."),
    _t("reminder", "en", "email", "Hi {first_name},\n\nIt will soon be time for your next {treatment_name} at {clinic_name}.\n\n"
       "Reply to this email with a day that suits you and we will find a time.", "Time to plan your next visit"),
    _t("reminder", "fr", "email", "Bonjour {first_name},\n\nIl sera bientôt temps de prévoir votre prochain rendez-vous chez "
       "{clinic_name}, à la suite de votre {treatment_name}.\n\nRépondez à cet e-mail en nous indiquant le jour qui vous convient et "
       "nous vous trouverons un créneau.", "Votre prochain rendez-vous"),
    # ---- followup: due, and still not booked ----
    _t("followup", "en", "sms", "Hi {first_name}, a quick note from {clinic_name}: now is a good time for your next {treatment_name}. "
       "Which day would work for you?"),
    _t("followup", "fr", "sms", "Bonjour {first_name}, petit rappel de {clinic_name} : c'est le bon moment pour votre prochain "
       "rendez-vous. Quel jour vous conviendrait ?"),
    _t("followup", "en", "email", "Hi {first_name},\n\nA quick note from {clinic_name}: now is a good time for your next "
       "{treatment_name}, and we have not seen a booking from you yet.\n\nTell us which day would work for you and we will find a time.",
       "Shall we plan your next visit?"),
    _t("followup", "fr", "email", "Bonjour {first_name},\n\nUn petit rappel de {clinic_name} : c'est le bon moment pour votre prochain "
       "rendez-vous, et nous n'avons pas encore vu de réservation de votre part.\n\nDites-nous quel jour vous conviendrait et nous "
       "vous trouverons un créneau.", "Et si nous fixions votre prochain rendez-vous ?"),
    # ---- review ----
    _t("review", "en", "sms", "Hi {first_name}, thank you for visiting {clinic_name}. If you have a minute, we would value your honest "
       "review: {review_link}"),
    _t("review", "fr", "sms", "Bonjour {first_name}, merci de votre visite chez {clinic_name}. Si vous avez une minute, nous aimerions "
       "avoir votre avis sincère : {review_link}"),
    _t("review", "en", "email", "Hi {first_name},\n\nThank you for visiting {clinic_name}. If you have a minute, we would value your "
       "honest review. It helps us and the people who are looking for a clinic.\n\n{review_link}", "How was your visit?"),
    _t("review", "fr", "email", "Bonjour {first_name},\n\nMerci de votre visite chez {clinic_name}. Si vous avez une minute, nous "
       "aimerions avoir votre avis sincère. Il nous aide, et il aide les personnes qui cherchent une clinique.\n\n{review_link}",
       "Comment s'est passée votre visite ?"),
    # ---- package: sessions left that will expire ----
    _t("package", "en", "sms", "Hi {first_name}, you still have sessions left on your package at {clinic_name}. Reply to this message "
       "and we will find you a time before it expires."),
    _t("package", "fr", "sms", "Bonjour {first_name}, il vous reste des séances sur votre forfait chez {clinic_name}. Répondez à ce "
       "message et nous vous trouverons un créneau avant son expiration."),
    _t("package", "en", "email", "Hi {first_name},\n\nYou still have sessions left on your package at {clinic_name}, and we would not "
       "want you to lose them.\n\nReply to this email with a day that suits you and we will find you a time before it expires.",
       "You still have sessions left"),
    _t("package", "fr", "email", "Bonjour {first_name},\n\nIl vous reste des séances sur votre forfait chez {clinic_name} et il serait "
       "dommage de les perdre.\n\nRépondez à cet e-mail en nous indiquant le jour qui vous convient et nous vous trouverons un créneau "
       "avant son expiration.", "Il vous reste des séances"),
    # ---- call scripts: staff read them out ----
    _t("reactivation", "en", "call", "Hi {first_name}, this is {clinic_name}. We noticed it has been a while since your last visit and "
       "wanted to check in. Would you like us to find a time for you to come in?"),
    _t("reactivation", "fr", "call", "Bonjour {first_name}, ici {clinic_name}. Nous avons remarqué que votre dernière visite remonte à un "
       "moment et voulions prendre de vos nouvelles. Souhaitez-vous que nous vous trouvions un créneau ?"),
    _t("thanks", "en", "call", "Hi {first_name}, this is {clinic_name}. Thank you for your visit. We wanted to ask how you feel after your "
       "{treatment_name}. Do you have any question for the team?"),
    _t("thanks", "fr", "call", "Bonjour {first_name}, ici {clinic_name}. Merci pour votre visite. Nous voulions savoir comment vous vous "
       "sentez après votre {treatment_name}. Avez-vous une question pour l'équipe ?"),
    _t("reminder", "en", "call", "Hi {first_name}, this is {clinic_name}. It will soon be time for your next {treatment_name}. Would you like "
       "us to book a time for you now?"),
    _t("reminder", "fr", "call", "Bonjour {first_name}, ici {clinic_name}. Il sera bientôt temps de prévoir votre prochain rendez-vous. "
       "Souhaitez-vous que nous vous réservions un créneau dès maintenant ?"),
    _t("followup", "en", "call", "Hi {first_name}, this is {clinic_name}. Now is a good time for your next {treatment_name}, and we have not "
       "seen a booking from you yet. Which day would work for you?"),
    _t("followup", "fr", "call", "Bonjour {first_name}, ici {clinic_name}. C'est le bon moment pour votre prochain rendez-vous et nous n'avons "
       "pas encore vu de réservation de votre part. Quel jour vous conviendrait ?"),
    _t("review", "en", "call", "Hi {first_name}, this is {clinic_name}. Thank you for visiting us. If you have a minute, we would value your "
       "honest review. May we send you the link?"),
    _t("review", "fr", "call", "Bonjour {first_name}, ici {clinic_name}. Merci de votre visite. Si vous avez une minute, nous aimerions avoir "
       "votre avis sincère. Pouvons-nous vous envoyer le lien ?"),
    _t("package", "en", "call", "Hi {first_name}, this is {clinic_name}. You still have sessions left on your package, and we would not want "
       "you to lose them. Shall we find a time for you before it expires?"),
    _t("package", "fr", "call", "Bonjour {first_name}, ici {clinic_name}. Il vous reste des séances sur votre forfait et il serait dommage de "
       "les perdre. Voulez-vous que nous vous trouvions un créneau avant son expiration ?"),
]
