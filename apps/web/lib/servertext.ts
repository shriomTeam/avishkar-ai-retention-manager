import type { Lang } from "@/lib/i18n";

/* The API writes some short labels and lines in English (badges, card context, signals, states).
   This turns the known ones into French. Anything it does not know stays as the API sent it. */
const EXACT: Record<string, string> = {
  "Rebook after must be a number of days": "Le délai de retour doit être un nombre de jours",
  "The duration must be a number of minutes": "La durée doit être un nombre de minutes",
  "The duration must be between 1 minute and 24 hours": "La durée doit être entre 1 minute et 24 heures",
  "The price must be a number": "Le prix doit être un nombre", "The price must be less than 1,000,000": "Le prix doit être inférieur à 1 000 000", "The price must be 0 or more": "Le prix doit être positif ou nul",
  "The service needs a name": "La prestation doit avoir un nom",
  "The service name needs at least one letter or digit": "Le nom de la prestation doit contenir au moins une lettre ou un chiffre",
  "Another service already has this name": "Une autre prestation porte déjà ce nom", "The reminder group needs a name": "Le groupe de rappel doit avoir un nom",
  "File is larger than 5 MB": "Le fichier dépasse 5 Mo",
  "The column choices could not be read": "Le choix des colonnes n'a pas pu être lu",
  "Old Excel files (.xls) are not supported. Save the file as .xlsx or .csv and try again.": "Les anciens fichiers Excel (.xls) ne sont pas pris en charge. Enregistrez le fichier en .xlsx ou .csv et réessayez.",
  "This file could not be opened as an Excel workbook.": "Ce fichier n'a pas pu être ouvert comme classeur Excel.",
  "No table with a header row was found in this file.": "Aucun tableau avec une ligne d'en-tête n'a été trouvé dans ce fichier.",
  "No service name column was found. Name the column 'Service' (or use the template) and try again.": "Aucune colonne de nom de prestation trouvée. Nommez la colonne « Prestation » (ou utilisez le modèle) et réessayez.",
  "This looks like a client file, not a list of services. Import it in Settings > Data import.": "Ceci ressemble à un fichier clients, pas à une liste de prestations. Importez-le dans Paramètres > Import de données.",
  "The file has a service column but no service in it.": "Le fichier a une colonne de prestations mais aucune prestation dedans.",
  Critical: "Critique", High: "Élevé", Watch: "À surveiller", Growth: "Croissance", Upsell: "Vente additionnelle",
  "Reach out": "Contact", Reactivation: "Réactivation", "CSV upload": "Import CSV", "Dormant reactivation": "Réactivation des inactifs", "Treatment-cycle recall": "Rappel du cycle de soin", "Package expiration recovery": "Récupération de forfaits expirants", "Service recovery calls": "Appels de rattrapage", "Treatment recall": "Rappel de soin", "Package expiring": "Forfait bientôt expiré",
  "Service recovery": "Rattrapage de service", "Follow up on reply": "Suivi d'une réponse", "Reply to patient": "Réponse au patient",
  "Review request": "Demande d'avis", "Membership pitch": "Proposition d'abonnement", "Text typed by staff": "SMS écrit par l'équipe",
  Text: "SMS", Email: "E-mail", Call: "Appel",
  // nurture cards
  "Thank you": "Merci", "Due soon": "Bientôt à renouveler", Overdue: "En retard",
  "Message with a re-booking offer": "Message avec une offre de nouveau rendez-vous", "Review request message": "Message de demande d'avis",
  "Membership pitch at the next visit": "Proposition d'abonnement à la prochaine visite",
  "Call or text the patient back today": "Appeler le patient ou lui répondre par SMS aujourd'hui", "Personal call to resolve the concern": "Appel personnel pour régler le problème",
  "Read the patient's reply first. Thank them, answer the question or concern, and offer a time to book.": "Lisez d'abord la réponse du patient. Remerciez-le, répondez à sa question ou à son problème, puis proposez un créneau.",
  "Thank-you message after the visit": "Message de remerciement après la visite", "Follow-up to rebook": "Relance pour reprendre rendez-vous",
  "Reminder: treatment coming due": "Rappel : soin bientôt à renouveler",
  "Thank-you after visit": "Remerciement après la visite", "Treatment due reminder": "Rappel de soin à renouveler",
  "Rebooking follow-up": "Relance de prise de rendez-vous", "Rebooking call": "Appel de prise de rendez-vous",
  "Nurture: thank-you": "Fidélisation : remerciement", "Nurture: treatment due": "Fidélisation : soin à renouveler",
  "Nurture: follow-up": "Fidélisation : relance", "Nurture: rebooking call": "Fidélisation : appel",
  "Draft to approve": "Brouillon à approuver", "Needs a person": "Besoin d'une personne", "Patient wrote": "Le patient a écrit",
  "AI replied": "L'IA a répondu", Sent: "Envoyé", Patient: "Patient", "Automatic reply": "Réponse automatique",
  "AI reply (auto-reply)": "Réponse de l'IA (réponse automatique)", Message: "Message",
  "Patient opted out of texts": "Le patient a refusé les SMS", "No text-message consent": "Pas de consentement aux SMS",
  "No mobile number": "Pas de numéro de mobile", "No email consent": "Pas de consentement aux e-mails",
  "No email address": "Pas d'adresse e-mail", "No phone number": "Pas de numéro de téléphone",
  "At check-in:": "À l'accueil :", "Context:": "Contexte :", "Preparing the message...": "Préparation du message…",
  "No approved message fits this patient yet. Write your own, or call them.": "Aucun message approuvé ne convient encore à ce patient. Écrivez le vôtre ou appelez-le.",
  "No approved message for this patient yet. Write your own text, or call them.": "Pas encore de message approuvé pour ce patient. Écrivez votre propre texte ou appelez-le.",
  "No approved message for this channel yet": "Pas encore de message approuvé pour ce canal", "No approved message yet": "Pas encore de message approuvé",
  "Replace the text in curly braces before sending": "Remplacez le texte entre accolades avant l'envoi",
  "Flag at check-in": "Signaler à l'accueil", "Mark as called": "Marquer comme appelé", "Approve & send": "Approuver et envoyer",
  Script: "Script", Edit: "Modifier", "next 90 days (estimate)": "90 prochains jours (estimation)",
  "Single visit and no rebooking (most new patients never return)": "Une seule visite et pas de nouveau rendez-vous (la plupart des nouveaux patients ne reviennent pas)",
  "Not connected": "Non connecté", "Coming soon": "Bientôt disponible", "Connected · syncing": "Connecté · synchronisation en cours",
  "Available · upload any time": "Disponible · import possible à tout moment", "Test mode · messages are not delivered": "Mode test · les messages ne sont pas livrés",
  "Needs a sending number": "Numéro d'envoi requis", "Needs sender details": "Coordonnées de l'expéditeur requises",
  "Not connected · coming soon": "Non connecté · bientôt disponible", "Enabled · routes to front desk": "Activé · envoyé à l'accueil",
  "Not recorded": "Non enregistré", "SMS (Twilio)": "SMS (Twilio)", "Email (SendGrid)": "E-mail (SendGrid)", "WhatsApp Business": "WhatsApp Business",
  "Phone call tasks": "Tâches d'appel téléphonique", "HIPAA BAA signed": "BAA HIPAA signé", "TCPA consent tracking": "Suivi du consentement TCPA",
  "Data processing agreement": "Accord de sous-traitance des données", "GDPR consent tracking": "Suivi du consentement RGPD",
  "Ask your Avishkar contact": "Demandez à votre contact Avishkar",
  "Add your clinic's postal address in Settings > Connections > Email first (required by anti-spam law)":
    "Ajoutez d'abord l'adresse postale de votre clinique dans Réglages > Connexions > E-mail (exigé par la loi contre le spam)",
  Demo: "Démo", "This week": "Cette semaine", Unattributed: "Non attribué", "—": "—",
  "The file has no data rows": "Le fichier ne contient aucune ligne de données", "The file is empty": "Le fichier est vide",
  "File is larger than 20 MB; split it": "Le fichier dépasse 20 Mo ; divisez-le",
  "This looks like an old Excel (.xls) file. Save it as .xlsx or CSV and try again.": "Ce fichier semble être un ancien fichier Excel (.xls). Enregistrez-le en .xlsx ou en CSV, puis réessayez.",
  "The file is not a valid Excel (.xlsx) file": "Ce n'est pas un fichier Excel (.xlsx) valide", "The Excel file is too large": "Le fichier Excel est trop volumineux",
  "No sheet found in the Excel file": "Aucune feuille trouvée dans le fichier Excel",
  Clients: "Clients", Appointments: "Rendez-vous", "Sales / invoices": "Ventes / factures",
  Visit: "Visite", "Last visit": "Dernière visite", Staff: "Équipe", Owner: "Propriétaire",
  sent: "envoyé", queued: "en attente", escalated: "escaladé", replied: "répondu", done: "terminé",
  never: "jamais", unknown: "inconnu",
  // reasons shown when a send is skipped or blocked
  "no consent": "pas de consentement", "opted out": "désabonné", "quiet hours": "heures calmes", "7 day limit": "limite de 7 jours",
  "no contact": "pas de contact", "no phone": "pas de téléphone", "no email": "pas d'e-mail", "no sms consent": "pas de consentement aux SMS",
  "no email consent": "pas de consentement aux e-mails", "no mobile": "pas de mobile", "already booked": "rendez-vous déjà pris", "do not contact": "ne pas contacter",
  "no approved template": "pas de modèle approuvé", "template retired": "modèle retiré", "empty slot": "détail manquant", "medicine name": "nom de médicament",
  "too long": "trop long", "frequency limit": "limite de messages atteinte", "no phone number": "pas de numéro de téléphone", "no email address": "pas d'adresse e-mail",
  "No WhatsApp consent": "Pas de consentement WhatsApp", "no whatsapp consent": "pas de consentement WhatsApp",
  "Not delivered to US numbers": "Non livré aux numéros américains", "not delivered to us numbers": "non livré aux numéros américains",
  "whatsapp us number": "numéro américain, non livré par WhatsApp", "whatsapp needs reconnect": "WhatsApp doit être reconnecté",
  "whatsapp offers stopped": "le patient a désactivé les offres WhatsApp",
  "not confirmed": "non confirmé", "Not confirmed": "Non confirmé", "WhatsApp not confirmed: it may have been delivered, and is not sent again": "WhatsApp non confirmé : le message est peut-être arrivé et n'est pas renvoyé",
  "SMS not confirmed: it may have been delivered, and is not sent again": "SMS non confirmé : le message est peut-être arrivé et n'est pas renvoyé",
  "This patient stopped WhatsApp messages. Only they can turn them on again, by sending START there": "Ce patient a arrêté les messages WhatsApp. Lui seul peut les réactiver, en y envoyant START",
  "This patient has no mobile number": "Ce patient n'a pas de numéro de mobile", "This patient is anonymised": "Ce patient est anonymisé",
  "whatsapp not connected": "WhatsApp non connecté", "whatsapp window closed": "plus de 24 heures depuis le message WhatsApp du patient",
  "WhatsApp is not connected": "WhatsApp n'est pas connecté", "Connected · no message approved by WhatsApp yet": "Connecté · aucun message approuvé par WhatsApp pour le moment",
  "A WhatsApp message goes out exactly as approved. Pick another message, or send a text or an email to write your own": "Un message WhatsApp part exactement tel qu'approuvé. Choisissez un autre message, ou envoyez un SMS ou un e-mail pour écrire le vôtre",
  "Needs attention · ask your Avishkar administrator": "À vérifier · contactez votre administrateur Avishkar", "Sent from the clinic's phone": "Envoyé depuis le téléphone de la clinique",
  "Your WhatsApp number is set by Avishkar. Ask your Avishkar administrator to change it.": "Votre numéro WhatsApp est défini par Avishkar. Demandez à votre administrateur Avishkar de le modifier.",
  "This number is not a WhatsApp sender in the Twilio account yet. Register it there first.": "Ce numéro n'est pas encore un expéditeur WhatsApp du compte Twilio. Enregistrez-le d'abord.",
  "Phone number must be in international format, for example +16025550100": "Le numéro doit être au format international, par exemple +33612345678",
  "This number is already used by another clinic": "Ce numéro est déjà utilisé par une autre clinique",
  "Only an approved WhatsApp message can be sent to Meta": "Seul un message WhatsApp approuvé peut être envoyé à Meta",
  // Connect WhatsApp
  "WhatsApp is not available yet": "WhatsApp n'est pas encore disponible",
  "This number sends to another site. Confirm that you want to move it here": "Ce numéro envoie ses messages à un autre site. Confirmez que vous voulez le déplacer ici",
  "Keeping the number in the WhatsApp Business app is not available yet": "Conserver le numéro dans l'application WhatsApp Business n'est pas encore possible",
  "This number is in the WhatsApp Business app. Choose to keep it in the app, then sign in again": "Ce numéro est dans l'application WhatsApp Business. Choisissez de le garder dans l'application, puis reconnectez-vous",
  "Meta did not confirm that this number is in the WhatsApp Business app. Try again in a minute": "Meta n'a pas confirmé que ce numéro est dans l'application WhatsApp Business. Réessayez dans une minute",
  "Meta did not say which number is in the WhatsApp Business app. Try again in a minute": "Meta n'a pas indiqué quel numéro est dans l'application WhatsApp Business. Réessayez dans une minute",
  "This number is in the WhatsApp Business app, and that is not available on this site yet": "Ce numéro est dans l'application WhatsApp Business, et ce n'est pas encore possible sur ce site",
  "Meta has not finished adding this number to the Cloud API. Try again in a few minutes": "Meta n'a pas fini d'ajouter ce numéro à l'API Cloud. Réessayez dans quelques minutes",
  "This number is in the WhatsApp Business app, so it is not registered. Leave the PIN empty": "Ce numéro est dans l'application WhatsApp Business : il n'est donc pas enregistré. Laissez le code PIN vide",
  "This WhatsApp number or account is already in use and cannot be connected here": "Ce numéro ou ce compte WhatsApp est déjà utilisé et ne peut pas être connecté ici",
  "WhatsApp is already connected. Disconnect it first": "WhatsApp est déjà connecté. Déconnectez-le d'abord",
  "Sign in with Meta again to reconnect": "Reconnectez-vous avec Meta pour rétablir la connexion",
  "The sign-in window expired. Start again": "La fenêtre de connexion a expiré. Recommencez",
  "Meta did not accept the sign-in. Start again": "Meta n'a pas accepté la connexion. Recommencez",
  "Could not reach Meta. Try again in a minute": "Impossible de joindre Meta. Réessayez dans une minute",
  "That WhatsApp account is not available with this sign-in": "Ce compte WhatsApp n'est pas accessible avec cette connexion",
  "That number does not belong to that WhatsApp account": "Ce numéro n'appartient pas à ce compte WhatsApp",
  // why a message template is refused
  "WhatsApp needs words between two details": "WhatsApp exige des mots entre deux détails",
  "A WhatsApp message may not start with a detail": "Un message WhatsApp ne peut pas commencer par un détail",
  "A WhatsApp message may not hold empty lines": "Un message WhatsApp ne peut pas contenir de lignes vides",
  "The greeting must use {first_name}": "L'accueil doit utiliser {first_name}",
  "The sender is missing: use {clinic_name}": "L'expéditeur manque : utilisez {clinic_name}",
  "A curly brace is not closed": "Une accolade n'est pas fermée",
  "Greets a person by name instead of using {first_name}": "Salue une personne par son nom au lieu d'utiliser {first_name}",
  "Holds a link or an address: use {booking_link}": "Contient un lien ou une adresse : utilisez {booking_link}",
  "Holds a digit: no dates, phone numbers, prices or counts": "Contient un chiffre : pas de dates, de numéros, de prix ni de quantités",
  "Makes a medical claim or a promise": "Contient une affirmation médicale ou une promesse",
  "Holds an offer or a price": "Contient une offre ou un prix",
  "Holds its own opt-out line: the system adds it": "Contient sa propre mention de désinscription : le système l'ajoute",
  "The email has no subject": "L'e-mail n'a pas d'objet",
  "A text message has no subject": "Un SMS n'a pas d'objet",
  "A call script has no subject": "Un script d'appel n'a pas d'objet",
  "A call script cannot hold a link": "Un script d'appel ne peut pas contenir de lien",
  "Does not look like French": "Ne semble pas être en français",
  "Does not look like English": "Ne semble pas être en anglais",
  "Almost the same as another message for these patients": "Presque identique à un autre message pour ces patients",
  "Uses a detail these patients may not have": "Utilise un détail que ces patients n'ont peut-être pas",
  "Write something in place of […]": "Écrivez quelque chose à la place de […]",
  "The text is the same": "Le texte est le même",
  "Say why, so the next drafts can be better": "Dites pourquoi, pour améliorer les prochains brouillons",
  "This message was approved, rejected or replaced already": "Ce message a déjà été approuvé, refusé ou remplacé",
  "Reload the page": "Rechargez la page",
  "There are enough versions already, in use or waiting for approval": "Il y a déjà assez de versions, en service ou en attente d'approbation",
  "The AI is off here": "L'IA est désactivée ici",
  "Write the message by hand instead": "Écrivez plutôt le message à la main",
  "The AI was asked many times today": "L'IA a été sollicitée de nombreuses fois aujourd'hui",
  "Try again tomorrow, or write the message yourself": "Réessayez demain ou écrivez le message vous-même",
  "This request was sent already": "Cette demande a déjà été envoyée",
  "We do not write to patients about this treatment": "Nous n'écrivons pas aux patients au sujet de ce soin",
  "Time since the last visit is only for win-back messages": "Le temps depuis la dernière visite concerne uniquement les messages de réactivation",
  "Choose one service, one category or one kind of treatment": "Choisissez une prestation, une catégorie ou un type de soin",
  "This is not in the clinic's records any more": "Ceci n'est plus dans les données de la clinique",
  "These criteria exist already": "Ces critères existent déjà",
  "Everyone else falls back on these messages": "Tous les autres patients reçoivent ces messages",
  "Stop using single messages instead": "Arrêtez plutôt d'utiliser certains messages",
  "Your role does not allow this": "Votre rôle ne le permet pas",
  "The code is not correct": "Le code n'est pas correct",
  "Sign in again": "Connectez-vous à nouveau",
  "Two-step sign-in is not available": "La connexion en deux étapes n'est pas disponible",
  "Too many attempts. Wait and try again": "Trop de tentatives. Patientez puis réessayez",
  "Choose a role": "Choisissez un rôle",
  "Role not found": "Rôle introuvable",
  "A role name must be 1 to 60 characters": "Le nom d'un rôle doit compter de 1 à 60 caractères",
  "This role name is already used": "Ce nom de rôle est déjà utilisé",
  "Choose at least one permission": "Choisissez au moins un accès",
  "A clinic can have at most 20 roles of its own": "Une clinique peut avoir au plus 20 rôles personnalisés",
  "People still have this role. Give them another role first": "Des personnes ont encore ce rôle. Donnez-leur d'abord un autre rôle",
};

const plural = (n: number, one: string, many: string) => (n < 2 ? one : many);

// What a file is missing, as the API names it (see REQUIRED in connectors/csv_ingest.py).
const MISSING: [string, string][] = [
  ["client (id, email or phone)", "client (identifiant, e-mail ou téléphone)"], ["start date", "date de début"],
  ["invoice id", "numéro de facture"], ["sale date", "date de vente"], ["amount", "montant"],
];

const FIELD_FR: Record<string, string> = {
  "Client name, email or phone": "nom, e-mail ou téléphone du client", Service: "Prestation", "Visit date": "Date de visite",
  "Consent (SMS, email or WhatsApp)": "Consentement (SMS, e-mail ou WhatsApp)",
};

const D = String.raw`(\d{4})-(\d{2})-(\d{2})`;
const frDate = (m: RegExpMatchArray, i: number) => `${m[i + 2]}/${m[i + 1]}/${m[i]}`;

// The default nurture step names, as the API names them in its messages.
const stepFr = (name: string) => ({ "Thank-you": "Remerciement", Reminder: "Rappel", "Follow-up": "Relance", Call: "Appel" } as Record<string, string>)[name] ?? name;

const RULES: [RegExp, (m: RegExpMatchArray) => string][] = [
  [/^This message names a prescription medicine: "(.+)"$/, (m) => `Ce message nomme un médicament sur ordonnance : « ${m[1]} »`],
  [/^Messages are paused\. Turn them on again to send\.$/, () => "Les messages sont en pause. Réactivez-les pour envoyer."],
  [/^Take out "(.+)": a message may not name a prescription medicine$/, (m) => `Retirez « ${m[1]} » : un message ne peut pas nommer un médicament sur ordonnance`],
  [/^Names a prescription medicine: (.+)$/, (m) => `Nomme un médicament sur ordonnance : ${m[1]}`],
  [/^Unknown detail: (.+)$/, (m) => `Détail inconnu : ${m[1]}`],
  [/^Message must be 1 to (\d+) characters$/, (m) => `Le message doit compter de 1 à ${m[1]} caractères`],
  [/^Longer than (\d+) characters$/, (m) => `Dépasse ${m[1]} caractères`],
  [/^The subject must be one line of at most (\d+) characters$/, (m) => `L'objet doit tenir sur une ligne de ${m[1]} caractères au plus`],
  // Bulk email messages
  [/^The subject is empty\.?$/, () => "L'objet est vide"],
  [/^The subject must be one line\.?$/, () => "L'objet doit tenir sur une ligne"],
  [/^The subject is longer than (\d+) characters\.?$/, (m) => `L'objet dépasse ${m[1]} caractères`],
  [/^The message is empty\.?$/, () => "Le message est vide"],
  [/^The text message is empty\.?$/, () => "Le SMS est vide"],
  [/^The text message is longer than (\d+) characters\.?$/, (m) => `Le SMS dépasse ${m[1]} caractères`],
  [/^Choose email, text message or WhatsApp\.?$/, () => "Choisissez l'e-mail, le SMS ou WhatsApp"],
  [/^Choose an approved WhatsApp message\.?$/, () => "Choisissez un message WhatsApp approuvé"],
  [/^WhatsApp is not connected\. Check the Connections page\.?$/, () => "WhatsApp n'est pas connecté. Vérifiez la page Connexions."],
  [/^Nobody on this list can receive the message\.?$/, () => "Personne sur cette liste ne peut recevoir le message"],
  [/^The message is too long\.?$/, () => "Le message est trop long"],
  [/^Use single braces for placeholders, like \{first_name\}\.?$/, () => "Utilisez des accolades simples pour les champs, par exemple {first_name}"],
  [/^Unknown placeholder: (.+?)\.?$/, (m) => `Champ inconnu : ${m[1]}`],
  [/^A placeholder was left unfilled\. Nothing was sent\.?$/, () => "Un champ n'a pas été rempli. Rien n'a été envoyé."],
  [/^Nobody on this list can receive the email\.?$/, () => "Personne sur cette liste ne peut recevoir l'e-mail"],
  [/^At most ([\d,]+) patients per campaign\. Select fewer\.?$/, (m) => `${m[1].replace(/,/g, " ")} patients au maximum par campagne. Sélectionnez-en moins.`],
  [/^The list changed since you looked at it\. Check the numbers and confirm again\.?$/, () => "La liste a changé depuis votre dernière consultation. Vérifiez les chiffres et confirmez à nouveau."],
  // CSV and Excel import messages. These come before the generic "a; b" rule below.
  [/^row (\d+): needs a client \(id, email or phone\) and a start date$/, (m) => `ligne ${m[1]} : un client (identifiant, e-mail ou téléphone) et une date de début sont requis`],
  [/^row (\d+): no id, email or phone$/, (m) => `ligne ${m[1]} : ni identifiant, ni e-mail, ni téléphone`],
  [/^row (\d+): needs an invoice id, a date and an amount$/, (m) => `ligne ${m[1]} : un numéro de facture, une date et un montant sont requis`],
  [/^row (\d+): date not understood \((.*)\)$/, (m) => `ligne ${m[1]} : date non reconnue (${m[2]})`],
  [/^No column found for: (.+)\. Columns in the file: (.*)$/, (m) =>
    `Colonne introuvable : ${MISSING.reduce((s, [en, fr]) => s.replace(en, fr), m[1])}. Colonnes du fichier : ${m[2]}`],
  [/^Choose a column for: (.+)$/, (m) => `Choisissez une colonne pour : ${m[1].split(", ").map((x) => FIELD_FR[x] ?? x).join(", ")}`],
  [/^row (\d+): (.+)$/, (m) => `ligne ${m[1]} : ${serverText("fr", m[2])}`],
  [/^Rebook after must be between (\d+) and (\d+) days$/, (m) => `Le délai de retour doit être entre ${m[1]} et ${m[2]} jours`],
  [/^There is already a service called (.+)$/, (m) => `Une prestation s'appelle déjà ${m[1]}`],
  [/^The (?:sheet '(.+)'|file) has more than ([\d,]+) rows; split it$/, (m) => `${m[1] ? `La feuille « ${m[1]} »` : "Le fichier"} compte plus de ${m[2].replace(/,/g, " ")} lignes ; divisez-le`],
  [/^file has more than ([\d,]+) rows; split it$/, (m) => `Le fichier compte plus de ${m[1].replace(/,/g, " ")} lignes ; divisez-le`],
  // nurture card context lines
  [new RegExp(`^(.+) · visited ${D} · next due ${D}$`), (m) => `${m[1]} · visite le ${frDate(m, 2)} · prochaine séance conseillée le ${frDate(m, 5)}`],
  [new RegExp(`^(.+) · due ${D} · every (\\d+) days$`), (m) => `${m[1]} · à renouveler le ${frDate(m, 2)} · tous les ${m[5]} jours`],
  [new RegExp(`^(.+) · due ${D} · no consent for messages: call to rebook$`), (m) => `${m[1]} · à renouveler le ${frDate(m, 2)} · pas de consentement aux messages : appeler pour reprendre rendez-vous`],
  [new RegExp(`^(.+) · overdue by (\\d+) days · reminder sent ${D}$`), (m) => `${m[1]} · ${m[2]} jours de retard · rappel envoyé le ${frDate(m, 3)}`],
  [/^(.+) · overdue by (\d+) days · no booking after (\d+) messages$/, (m) => `${m[1]} · ${m[2]} jours de retard · pas de réservation après ${m[3]} messages`],
  [/^Patient wrote: "(.*)"$/, (m) => `Le patient a écrit : « ${m[1]} »`],
  // why to call or talk to this patient (written by our own code: the name, then the card's context line)
  [/^(.+?) has not visited recently\. (.+)$/, (m) => `${m[1]} n'est pas venu récemment. ${serverText("fr", m[2])}`],
  [/^(.+?) is a regular and is not on a membership\. (.+)$/, (m) => `${m[1]} vient régulièrement et n'a pas d'abonnement. ${serverText("fr", m[2])}`],
  [/^(.+?) has not rebooked (.+?)\. (.+)$/, (m) => `${m[1]} n'a pas repris rendez-vous pour ${m[2]}. ${serverText("fr", m[3])}`],
  // nurture workflow errors
  [/^(.+) and (.+) are on the same day; move one of them$/, (m) => `${stepFr(m[1])} et ${stepFr(m[2])} tombent le même jour ; déplacez l'une des deux`],
  [/^A client can only lapse after the last step$/, () => "Le cycle ne peut s'arrêter qu'après la dernière étape"],
  [/^Every step needs a name$/, () => "Chaque étape doit avoir un nom"],
  [/^(.+): days must be between (\d+) and (\d+)$/, (m) => `${stepFr(m[1])} : le nombre de jours doit être entre ${m[2]} et ${m[3]}`],
  [/^(.+): choose when it happens and what it does$/, (m) => `${stepFr(m[1])} : choisissez quand elle a lieu et ce qu'elle fait`],
  [/^A workflow has at most (\d+) steps$/, (m) => `Un parcours compte au plus ${m[1]} étapes`],
  [/^(\d+) patients? needs? you today$/, (m) => `${m[1]} ${plural(+m[1], "patient a", "patients ont")} besoin de vous aujourd'hui`],
  [/^(.+), (\d+) (\w+) · (\d+) contacted · (\d+) completed yesterday · ((?:CA\$|CHF |\$|€|£)[\d,]+) recovered this week$/,
    (m) => `${DAYS[m[1]] ?? m[1]} ${m[2]} ${FULL_MONTHS[m[3]] ?? m[3]} · ${m[4]} ${plural(+m[4], "contacté", "contactés")} · ${m[5]} terminés hier · ${money(m[6])} récupérés cette semaine`],
  // Why a patient is on the Today list: "Top spender, 100 days overdue", "Package ends in 5 days" ...
  [/^(?:(?:Top spender|High spender|\d+ days overdue|Package ends (?:today|in \d+ days?)|Missed last appointment)(?:, |$))+$/, (m) =>
    m[0].split(", ").map((part) => {
      let x: RegExpMatchArray | null;
      if (part === "Top spender") return "Meilleur client";
      if (part === "High spender") return "Gros client";
      if (part === "Missed last appointment") return "Dernier rendez-vous manqué";
      if (part === "Package ends today") return "Le forfait se termine aujourd'hui";
      if ((x = part.match(/^(\d+) days overdue$/))) return `${x[1]} jours de retard`;
      if ((x = part.match(/^Package ends in (\d+) days?$/))) return `Le forfait se termine dans ${x[1]} ${plural(+x[1], "jour", "jours")}`;
      return part;
    }).map((x, i) => (i ? x.charAt(0).toLowerCase() + x.slice(1) : x)).join(", ")],
  [/^(.+?) · overdue by (\d+) days · ((?:CA\$|CHF |\$|€|£)[\d,]+) LTV$/, (m) => `${m[1]} · ${m[2]} jours de retard · ${ltv(m[3])}`],
  [/^(.+) · (\d+) days since last visit · ((?:CA\$|CHF |\$|€|£)[\d,]+) LTV$/, (m) => `${m[1]} · ${m[2]} jours depuis la dernière visite · ${ltv(m[3])}`],
  [/^(.+?) · ((?:CA\$|CHF |\$|€|£)[\d,]+) LTV$/, (m) => `${m[1]} · ${ltv(m[2])}`],
  [/^(.+?) · overdue by (\d+) days$/, (m) => `${m[1]} · ${m[2]} jours de retard`],
  [/^(\d+) days since last visit, usual gap is (\d+)$/, (m) => `${m[1]} jours depuis la dernière visite, intervalle habituel : ${m[2]}`],
  [/^(\d+) days since last visit$/, (m) => `${m[1]} jours depuis la dernière visite`],
  [/^Loyal patient · (\d+) visits · last visit (\d+) days ago$/, (m) => `Patient fidèle · ${m[1]} visites · dernière visite il y a ${m[2]} jours`],
  [/^(\d+) (.+) visits this year · not on a membership · next visit in (\d+) days$/,
    (m) => `${m[1]} visites « ${m[2]} » cette année · sans abonnement · prochaine visite dans ${m[3]} jours`],
  [/^(.+) · (\d+) sessions? expires? in (\d+) days$/, (m) => `${m[1]} · ${m[2]} ${plural(+m[2], "séance expire", "séances expirent")} dans ${m[3]} jours`],
  [/^(.+) · (\d+) sessions? expire in (\d+) days$/, (m) => `${m[1]} · ${m[2]} ${plural(+m[2], "séance expire", "séances expirent")} dans ${m[3]} jours`],
  [/^(\d+) missed or cancelled appointments? in a row$/, (m) => `${m[1]} ${plural(+m[1], "rendez-vous manqué ou annulé", "rendez-vous manqués ou annulés")} d'affilée`],
  [/^Spend down (\d+)% vs the 6 months before$/, (m) => `Dépenses en baisse de ${m[1]} % par rapport aux 6 mois précédents`],
  [/^(\d+) session\(s\) left on a package that expires in (\d+) days$/, (m) => `${m[1]} séance(s) restante(s) sur un forfait qui expire dans ${m[2]} jours`],
  [/^([↑↓]) (\d+) since last week$/, (m) => `${m[1]} ${m[2]} depuis la semaine dernière`],
  [/^\+((?:CA\$|CHF |\$|€|£)[\d,]+) revenue$/, (m) => `+${money(m[1])} de revenus`],
  [/^of ([\d,]+) patients$/, (m) => `sur ${m[1].replace(/,/g, " ")} patients`],
  [/^(\d+)% of dormant$/, (m) => `${m[1]} % des inactifs`],
  [/^(\d+) days$/, (m) => `${m[1]} jours`],
  [/^(\d+) visits(?: · last was (.+))?$/, (m) => `${m[1]} ${plural(+m[1], "visite", "visites")}${m[2] ? ` · dernier soin : ${m[2]}` : ""}`],
  [/^(.+?) · added by (.+)$/, (m) => `${m[1]} · ajouté par ${m[2]}`],
  [/^(.+) by (text message|email|WhatsApp message|phone call)(?: \+ (text message|email|WhatsApp message|phone call))*$/, (m) => frAction(m[0])],
  [/^W-(\d+)$/, (m) => `S-${m[1]}`],
  [/^(\d{2}) (\w{3}) (\d{4})$/, (m) => `${m[1]} ${MONTHS[m[2]] ?? m[2]} ${m[3]}`],
  [/^(.+) · usually (.+)$/, (m) => `${m[1]} · habituellement ${m[2]}`],
  [/^usually (.+)$/, (m) => `habituellement ${m[1]}`],
  [/^(.+); (.+)$/, (m) => `${serverText("fr", m[1])} ; ${serverText("fr", m[2])}`],
  [/^Sync error · (.*)$/, (m) => `Erreur de synchronisation · ${m[1]}`],
  [/^Connected · sends from (.+)$/, (m) => `Connecté · envoie depuis ${m[1]}`],
  [/^Active · signed (.+)$/, (m) => `Actif · signé le ${serverText("fr", m[1])}`],
  [/^([\d,]+) patients opted in$/, (m) => `${m[1].replace(/,/g, " ")} patients ont donné leur consentement`],
  [/^Staff: (.+)$/, (m) => `Équipe : ${m[1]}`],
  [/^AI reply, approved by (.+)$/, (m) => `Réponse de l'IA, approuvée par ${m[1]}`],
  [/^Message, approved by (.+)$/, (m) => `Message, approuvé par ${m[1]}`],
];

const DAYS: Record<string, string> = { Monday: "lundi", Tuesday: "mardi", Wednesday: "mercredi", Thursday: "jeudi", Friday: "vendredi", Saturday: "samedi", Sunday: "dimanche" };
const FULL_MONTHS: Record<string, string> = { January: "janvier", February: "février", March: "mars", April: "avril", May: "mai", June: "juin", July: "juillet", August: "août", September: "septembre", October: "octobre", November: "novembre", December: "décembre" };
const MONTHS: Record<string, string> = { Jan: "janv.", Feb: "févr.", Mar: "mars", Apr: "avr.", May: "mai", Jun: "juin", Jul: "juil.", Aug: "août", Sep: "sept.", Oct: "oct.", Nov: "nov.", Dec: "déc." };
const CH: Record<string, string> = { "text message": "SMS", email: "e-mail", "WhatsApp message": "WhatsApp", "phone call": "appel" };
function frAction(s: string) {
  const [kind, rest] = s.split(/ by (?=text message|email|WhatsApp message|phone call)/);
  return `${EXACT[kind] ?? kind} par ${rest.split(" + ").map((c) => CH[c] ?? c).join(" + ")}`;
}
const money = (amount: string) => {
  const symbol = amount.match(/^\D+/)?.[0] ?? "$";
  return `${Math.round(Number(amount.slice(symbol.length).replace(/,/g, ""))).toLocaleString("fr-FR")} ${symbol.trim()}`;
};
const ltv = (amount: string) => `${money(amount)} de valeur à vie`;

// Nurture card lines carry ISO dates (so the rules above can read them); in English show them as "Dec 16, 2026".
const NURTURE_LINE = / · (visited|due|overdue by) /;
const enDate = (y: string, m: string, d: string) =>
  new Date(Date.UTC(+y, +m - 1, +d)).toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });

export function serverText(lang: Lang, text: string | null | undefined): string {
  if (!text) return text ?? "";
  if (lang !== "fr") return NURTURE_LINE.test(text) ? text.replace(/(\d{4})-(\d{2})-(\d{2})/g, (_, y, m, d) => enDate(y, m, d)) : text;
  if (EXACT[text]) return EXACT[text];
  for (const [re, fn] of RULES) {
    const m = text.match(re);
    if (m) return fn(m);
  }
  return text;
}
