# MAI-Home — Participant Privacy Notice

> **Status: DRAFT — pending review by TU/e Privacy Office and Ethics Committee.**
> This document is the participant-facing notice required under GDPR Art. 13.
> The bilingual versions below (EN + NL) are the texts that will be linked from
> the `/help` command and from the consent form. Do not link from the bot until
> reviewed and signed off.
>
> **2026-11-30, updated: AI processing** (both languages). The personal advice, the automated
> check on messages and photo analysis now run through the TU/e AI gateway (Portkey), see
> `docs/DECISIONS.md` ADR-013 and ADR-014. Voice transcription and spoken replies stay with OpenAI.
> ⚠️ **Note for the controller, not for participants:** the in-bot consent text and the DPIA/RoPA
> still name OpenAI for this processing and need the same update.
>
> **2026-08-08 — added: "If you send a photo" / "Als je een foto stuurt"** (both languages).
> The bot's photo handling was live but was not described to participants anywhere.
> ⚠️ **Note for the controller, not for participants:** the in-bot consent text still does
> not mention photographs. Updating this notice does not by itself make consent for the
> photo feature informed — see `docs/DPIA.md` §11.2.

---

## English version

### Who is responsible for your data?

**Controller:** Eindhoven University of Technology (TU/e), Department [TO BE COMPLETED].
**Researcher / contact:** Parsa Safaee — `p.safaee@tue.nl`
**Data Protection Officer (TU/e):** `privacy@tue.nl`
**Supervising regulator:** Autoriteit Persoonsgegevens (`autoriteitpersoonsgegevens.nl`).

### Why we collect your data

MAI-Home is a research prototype investigating how a conversational assistant can give personalised advice on home energy use and indoor comfort. We collect your answers to a 17-question assessment and your follow-up chat with the assistant. We use this to:

1. Generate the personalised advice you receive in response.
2. Study how participants interact with such an assistant (anonymised analysis only).
3. Improve the assessment for future research iterations.
4. Produce **combined statistics** about housing and comfort, shown in a separate web portal intended for housing associations — see below.

### The housing-association portal

Alongside the chat assistant, the project runs a web portal (`maihometools.com`) that shows
**combined figures** worked out from participants' answers — for example, how many homes in an
area report draughts or single glazing. It is meant to help housing associations decide where to
improve homes.

What that portal **never** contains: your messages, your voice notes, your photos, your Telegram
ID or username. It is built from questionnaire answers only, and it runs on a separate database
that has no access to your conversations.

Two things you should know plainly:

- **The figures are currently exact and not rounded.** Where only one participant in an area has
  answered, that area's figure reflects that one person. In a small area, someone who already
  knew you had taken part might be able to tell which answers were yours.
- **No housing association has been given access yet.** Before any is, the project must record a
  legal basis for sharing with them, and name them. If you would rather your answers were not
  included in these combined figures, tell the researcher and they will be excluded.

### Legal basis

- **General data (Art. 6(1)(a) GDPR):** your **explicit consent**, given by tapping "I agree" before the assessment starts.
- **Health-related answers (Art. 9(2)(a) GDPR):** your **explicit consent** to process special-category data. Question 5 ("health conditions in your household") falls under this category. Tapping "I agree" includes consent for this specific question.

You can withdraw consent at any time without giving a reason — use `/withdraw` in the chat, or email the researcher.

### What we collect

| Category | Examples |
|---|---|
| Identification | Your Telegram user ID, username, and chat ID |
| Demographics | Postcode (first 4 digits), country, household size, home type |
| Household state | Heating system, ventilation, glazing, electricity contract, utilities |
| Lifestyle | Indoor activities (smoking, cooking frequency, etc.), portable appliances |
| Health (special category) | Conditions in the household that need a stable indoor environment (Q5) |
| Preferences | Willingness to invest, decision-making in the household |
| Conversation | Text and voice messages you send to the bot, and the bot's replies |
| Photos (only if you send one) | The photo itself, and a written description of it made by an AI model — see "If you send a photo" below |
| Moderation log | If a message is flagged by automated moderation, a snippet is logged with a category label |

We do **not** collect: real name, email address, exact home address, financial accounts, browsing history, or anything outside the chat.

### If you send a photo

**You never have to send a photo.** The assessment and the advice work entirely through text.
Sending a photo is your choice, and nothing in the study depends on it. If you do send one,
here is exactly what happens.

**An AI model looks at it and writes a description.** Your photo is sent through Eindhoven
University of Technology's AI gateway (Portkey) to an OpenAI image model (`gpt-4o`) hosted on Microsoft
Azure in the EU, which looks at it and writes a short description in words. At the moment we ask the model to describe:

- what the room looks like — lighting, windows, whether they are covered, curtains, how cluttered it is;
- **how many people it can see, and roughly who they seem to be** (for example: "3 people — 1 adult, 2 children");
- **anything it notices about what is going on** (for example: "TV on during daylight", "heater next to an open window").

It then suggests one small, low-cost thing you might try. That suggestion is what you get back
in the chat.

**Please avoid photographing other people.** We would rather you photographed the room than the
people in it. In particular:

- **Please do not photograph children.** They have not agreed to take part in this study and we have no way to ask them.
- Please try to keep other people — family, visitors, carers — out of the frame.
- Please avoid medicines, medical equipment, letters, documents, screens, or anything with a name on it.
- Please do not send photos of anyone else's home.

We ask this because a photo of a room can accidentally show things we never asked about and do
not want — someone's health, someone's beliefs, or simply someone who never signed up.

**What is written down, and what is not.** The model's description is **not** saved into your
chat history. Your chat history records only that a photo arrived, as the word `[image]` — the
description is not stored there, and neither is any caption you wrote.

**How long the photo is kept.** Your photo and its description stay in our system's technical
run logs — the record our software keeps of each thing it does — on our server in the
Netherlands. They are deleted automatically **14 days** after you send them — in practice
within a few hours after that, because the clean-up runs on a cycle rather than to the second.
This is a setting we have chosen and written down, not something we leave to chance, and we
have tested that the photo file itself really is erased from the disk at that point, not just
the entry that points to it. Your photo is also kept in your own Telegram chat, on Telegram's servers, under
Telegram's rules, until you delete it there.

**How the photo is stored.** The photo file is kept on an **encrypted** part of our server's
disk. The key that unlocks it is held separately from the disk the photo is on, so if that disk
were ever copied, stolen, or thrown away, the photos on it could not be read. We should be
honest about the limit of this: the encryption protects the photo from someone who gets hold of
the *disk*. It does not protect it from someone who is already logged in to the server itself —
for that, we rely on the fact that only the researcher has an account.

**If you use `/delete` or `/withdraw`, this now reaches your photo too.** Since 8 August 2026
`/delete` also erases your photos and voice messages from those technical run logs, along with
your answers and chat history. It is not quite instant — the photo is removed within about
fifteen minutes rather than the same second — but you no longer have to wait out the 14 days,
and you no longer have to ask us by hand. If you want confirmation that it has been done, email
`p.safaee@tue.nl` and we will check and tell you.

**If you send a photo before you have agreed to take part**, or before you have chosen a
language, we do not analyse it: it is not sent to any AI model and no description is made. Telegram
will already have delivered the photo to our server by that point, and it is deleted with the
rest of the run log on the same 14-day schedule.

### Who else processes your data (sub-processors)

| Processor | Role | Location | Safeguard |
|---|---|---|---|
| **Telegram** | Transports every message between you and the bot; stores chat history on their servers | Global (data may sit outside the EU) | Telegram's own privacy policy; no DPA available for bot operators |
| **SURF B.V.** | Hosts the server (SURFResearchCloud) | Netherlands | SURF processing terms |
| **Eindhoven University of Technology, AI gateway (Portkey)** | Routes the requests that generate your personal advice, the automated check on your messages and, if you send a photo, the photo itself and its description, to AI models under TU/e's agreements. The models are OpenAI's gpt-4o, hosted on Microsoft Azure in the EU region, with Anthropic Claude on Amazon Web Services in the EU as a fallback | EU | TU/e agreements with Portkey, Microsoft and Amazon Web Services |
| **OpenAI Ireland Ltd.** | Transcribes voice messages (Whisper) and creates the spoken version of each reply | EU (Ireland) for storage; US for processing | OpenAI DPA, EU SCCs, Data Privacy Framework |
| **Google LLC (Gmail)** | Carries e-mail sent by the system: operational alerts to the researcher, and a **twice-monthly off-site backup of the research database** sent to the study's principal investigator. That backup **does contain your data**, but it is encrypted before it leaves the server with a passphrase Google does not hold, so Google cannot read it | US | Google DPA, SCCs, DPF |
| **Zippopotam.us** | Converts the first four digits of your postcode into approximate map coordinates, so the assistant can look up your local weather | US | Public API, no account; receives postcode + country only |
| **Open-Meteo** | Returns the weather for those approximate coordinates | Germany (EU) | Public API, no account; receives coordinates only, never your postcode or any identifier |
| **ENTSO-E** | Returns wholesale electricity prices for your country | EU (Belgium) | Public API; receives a country code only — **no personal data** |
| **Cloudflare, Inc.** | Carries traffic to the housing-association portal at `maihometools.com`. That portal shows **statistics calculated from participants' answers**, never your messages, photos or identifiers | US | Cloudflare DPA, SCCs, DPF |

Your message content is sent through the TU/e AI gateway on every interaction. Voice messages, and the spoken version of each reply, go to OpenAI. We do not share data with any commercial third party for advertising or profiling.

**No longer used.** Until August 2026 this notice also listed **SendGrid (Twilio)** for
operational e-mail and **Google Sheets** for a knowledge-base lookup. Neither is in use: e-mail
now goes via Gmail (above) and the Sheets lookup was removed. They are named here only so that
participants who read an earlier version can see what changed.

### International transfers

Some processors operate outside the European Economic Area. Transfers are protected by:
- EU Standard Contractual Clauses (SCCs), and/or
- EU–US Data Privacy Framework (DPF) where applicable.

### How long we keep your data

| Data | Retention |
|---|---|
| Your answers to the 17 questions | Kept until you withdraw, or until the research project ends (planned: [TO BE COMPLETED]), whichever is sooner |
| Chat history | Same as above |
| Consent record | Kept for the lifetime of the project as proof of lawful basis |
| Moderation log entries | 12 months from the date of the flag |
| Photos you send, and the description made from them | **14 days** in our system's technical run logs, then deleted automatically. The photo file is stored encrypted. `/delete` removes it sooner (within about 15 minutes). Also kept in your own Telegram chat until you delete it there |
| Voice messages you send | Same as photos: **14 days**, stored encrypted on the same part of the disk, and reached by `/delete` |
| Database backups | Encrypted backups kept for up to 6 months in a separate location |

When the project ends, identifiable data is either deleted or fully anonymised. Aggregated, anonymous findings may be published.

### Your rights

You have the right to:
- **Know** what we hold about you (Art. 15) — request a copy from the researcher
- **Correct** anything that's wrong (Art. 16)
- **Erase** your data (Art. 17) — use `/withdraw` in the chat, or email the researcher
- **Receive a copy** of your data in a machine-readable form (Art. 20)
- **Object** to specific uses (Art. 21)
- **Withdraw consent** at any time, with no consequence to you (Art. 7(3))
- **Lodge a complaint** with the Autoriteit Persoonsgegevens

To exercise any of these, email `p.safaee@tue.nl`. We respond within one calendar month.

### Automated decision-making

The personalised advice you receive is generated by an AI model (gpt-4o, through the TU/e AI gateway). This advice is **informational only** and does not produce legal or similarly significant effects on you. The system never makes decisions about benefits, services, or eligibility.

If you send a photo, an AI model also writes a description of it (see "If you send a photo"). That description can be wrong — a model can miscount people or misread an object — and it is used only to help write the tip you get back. It is never used to decide anything about you.

### Security

Data is stored on a server inside the EU. Connections use TLS encryption. Access to raw data is limited to the researcher. The system runs automated content moderation to refuse abusive or unsafe requests; refusals are logged for research-ethics auditing.

---

## Nederlandse versie

### Wie is verantwoordelijk voor jouw gegevens?

**Verwerkingsverantwoordelijke:** Technische Universiteit Eindhoven (TU/e), Faculteit [NOG IN TE VULLEN].
**Onderzoeker / contact:** Parsa Safaee — `p.safaee@tue.nl`
**Functionaris Gegevensbescherming (TU/e):** `privacy@tue.nl`
**Toezichthouder:** Autoriteit Persoonsgegevens (`autoriteitpersoonsgegevens.nl`).

### Waarom we jouw gegevens verzamelen

MAI-Home is een onderzoeksprototype dat bestudeert hoe een gespreksassistent persoonlijk advies kan geven over energiegebruik en wooncomfort. We verzamelen jouw antwoorden op een vragenlijst van 17 vragen en de chat die daarop volgt. We gebruiken dit om:

1. Het persoonlijke advies te genereren dat je terugkrijgt.
2. Te bestuderen hoe deelnemers met zo'n assistent omgaan (alleen geanonimiseerde analyse).
3. De vragenlijst te verbeteren voor toekomstig onderzoek.
4. **Gecombineerde statistieken** te maken over wonen en comfort, te zien in een apart webportaal voor woningcorporaties — zie hieronder.

### Het portaal voor woningcorporaties

Naast de chatassistent draait er een webportaal (`maihometools.com`) met **gecombineerde cijfers**
uit de antwoorden van deelnemers — bijvoorbeeld hoeveel woningen in een gebied tocht of enkel glas
melden. Het is bedoeld om woningcorporaties te helpen kiezen welke woningen ze verbeteren.

Wat er **nooit** in dat portaal staat: je berichten, je spraakberichten, je foto's, je
Telegram-ID of gebruikersnaam. Het is alleen gebouwd uit vragenlijst-antwoorden en draait op een
aparte database die geen toegang heeft tot je gesprekken.

Twee dingen die je moet weten:

- **De cijfers zijn op dit moment exact en niet afgerond.** Waar maar één deelnemer in een gebied
  heeft geantwoord, gaat dat cijfer over die ene persoon. In een klein gebied zou iemand die al
  wist dat jij meedeed daaruit kunnen afleiden wat jouw antwoorden waren.
- **Nog geen enkele woningcorporatie heeft toegang gekregen.** Voordat dat gebeurt, moet het
  project een rechtsgrond voor die deling vastleggen en de corporatie bij naam noemen. Wil je
  liever niet dat jouw antwoorden in deze gecombineerde cijfers zitten, laat het de onderzoeker
  weten en ze worden eruit gehaald.

### Rechtsgrond

- **Algemene gegevens (Art. 6(1)(a) AVG):** jouw **uitdrukkelijke toestemming**, gegeven door op "Ik ga akkoord" te tikken voor de vragenlijst begint.
- **Gezondheidsgegevens (Art. 9(2)(a) AVG):** jouw **uitdrukkelijke toestemming** om bijzondere categorie gegevens te verwerken. Vraag 5 ("gezondheidsproblemen in jouw huishouden") valt in deze categorie. Op "Ik ga akkoord" tikken omvat ook toestemming voor deze specifieke vraag.

Je kunt jouw toestemming op elk moment intrekken zonder reden — gebruik `/withdraw` in de chat, of mail de onderzoeker.

### Wat we verzamelen

| Categorie | Voorbeelden |
|---|---|
| Identificatie | Telegram user-ID, gebruikersnaam, chat-ID |
| Demografie | Postcode (eerste 4 cijfers), land, huishoudgrootte, woningtype |
| Woning | Verwarmingssysteem, ventilatie, beglazing, elektriciteitscontract |
| Leefstijl | Activiteiten binnen (roken, koken etc.), draagbare apparaten |
| Gezondheid (bijzondere categorie) | Aandoeningen in het huishouden die een stabiel klimaat vereisen (V5) |
| Voorkeuren | Bereidheid om te investeren, besluitvorming in huishouden |
| Gesprek | Tekst- en spraakberichten naar de bot, en antwoorden van de bot |
| Foto's (alleen als je er een stuurt) | De foto zelf, en een beschrijving in woorden die een AI-model ervan maakt — zie "Als je een foto stuurt" hieronder |
| Moderatielog | Bij gemarkeerd bericht wordt een tekstfragment + categorie gelogd |

We verzamelen **geen**: echte naam, e-mailadres, exact huisadres, bankgegevens, browsegedrag, of iets buiten de chat.

### Als je een foto stuurt

**Je hoeft nooit een foto te sturen.** De vragenlijst en het advies werken volledig via tekst.
Een foto sturen is jouw keuze, en niets in het onderzoek hangt ervan af. Stuur je er toch een,
dan gebeurt het volgende.

**Een AI-model bekijkt de foto en schrijft er een beschrijving van.** Jouw foto gaat via de
AI-gateway van de Technische Universiteit Eindhoven (Portkey) naar een beeldmodel van OpenAI (`gpt-4o`) op
Microsoft Azure in de EU, dat ernaar kijkt en er een korte beschrijving in woorden van maakt. Op dit moment vragen we het model om te
beschrijven:

- hoe de ruimte eruitziet — verlichting, ramen, of die bedekt zijn, gordijnen, hoeveel rommel er ligt;
- **hoeveel mensen het ziet, en ruwweg wie dat lijken te zijn** (bijvoorbeeld: "3 personen — 1 volwassene, 2 kinderen");
- **wat het opvalt aan wat er gaande is** (bijvoorbeeld: "tv aan bij daglicht", "kachel naast een open raam").

Daarna stelt het één klein, goedkoop ding voor dat je zou kunnen proberen. Die suggestie is wat
je terugkrijgt in de chat.

**Fotografeer alsjeblieft geen andere mensen.** We zien liever de ruimte dan de mensen erin. In
het bijzonder:

- **Fotografeer alsjeblieft geen kinderen.** Zij hebben niet ingestemd met dit onderzoek en wij kunnen het hun niet vragen.
- Probeer andere mensen — huisgenoten, bezoek, zorgverleners — buiten beeld te houden.
- Vermijd medicijnen, medische hulpmiddelen, brieven, documenten, schermen, of iets met een naam erop.
- Stuur geen foto's van andermans woning.

We vragen dit omdat een foto van een kamer per ongeluk dingen kan tonen waar we nooit om
gevraagd hebben en die we niet willen — iemands gezondheid, iemands overtuiging, of gewoon
iemand die zich nooit heeft aangemeld.

**Wat wordt opgeslagen, en wat niet.** De beschrijving van het model wordt **niet** in jouw
chatgeschiedenis opgeslagen. Daarin staat alleen dat er een foto binnenkwam, als het woord
`[image]` — de beschrijving staat er niet in, en een bijschrift dat je erbij typte ook niet.

**Hoe lang de foto bewaard blijft.** Jouw foto en de beschrijving ervan blijven in de
technische uitvoeringslogs van ons systeem — de administratie die onze software bijhoudt van
elke stap die hij zet — op onze server in Nederland. Die worden **14 dagen** nadat je ze hebt
gestuurd automatisch verwijderd — in de praktijk enkele uren daarna, omdat de opruiming in een
cyclus draait en niet op de seconde. Dat is een instelling die wij zelf hebben gekozen en
vastgelegd, niet iets wat we aan het toeval overlaten, en we hebben getest dat het
foto*bestand* op dat moment echt van de schijf verdwijnt — niet alleen de verwijzing ernaar.
Jouw foto blijft daarnaast in je eigen Telegram-chat staan, op de servers van Telegram, volgens
de regels van Telegram, tot je hem daar verwijdert.

**Hoe de foto wordt opgeslagen.** Het fotobestand staat op een **versleuteld** deel van de
schijf van onze server. De sleutel die het ontgrendelt bewaren we los van de schijf waar de
foto op staat, zodat de foto's onleesbaar zijn als die schijf ooit gekopieerd, gestolen of
weggegooid zou worden. We willen eerlijk zijn over de grens hiervan: de versleuteling beschermt
de foto tegen iemand die de *schijf* in handen krijgt. Ze beschermt de foto niet tegen iemand
die al op de server zelf is ingelogd — daarvoor vertrouwen we erop dat alleen de onderzoeker
een account heeft.

**Als je `/delete` of `/withdraw` gebruikt, bereikt dat nu ook jouw foto.** Sinds 8 augustus
2026 verwijdert `/delete` ook jouw foto's en spraakberichten uit die technische
uitvoeringslogs, samen met je antwoorden en je chatgeschiedenis. Het is niet helemaal
onmiddellijk — de foto is binnen ongeveer een kwartier weg in plaats van op dezelfde seconde —
maar je hoeft de 14 dagen niet meer af te wachten, en je hoeft het ons niet meer handmatig te
vragen. Wil je bevestiging dat het gebeurd is, mail dan `p.safaee@tue.nl` en we controleren het
en laten het je weten.

**Stuur je een foto voordat je hebt ingestemd** met deelname, of voordat je een taal hebt
gekozen, dan analyseren we hem niet: hij gaat naar geen enkel AI-model en er wordt geen beschrijving
gemaakt. Telegram heeft de foto op dat moment al bij onze server afgeleverd, en die wordt met
de rest van het uitvoeringslog volgens dezelfde termijn van 14 dagen verwijderd.

### Wie verwerkt jouw gegevens nog meer (sub-verwerkers)

| Verwerker | Rol | Locatie | Beveiliging |
|---|---|---|---|
| **Telegram** | Vervoert elk bericht; slaat chats op eigen servers op | Wereldwijd | Privacybeleid van Telegram zelf |
| **SURF B.V.** | Hosting (SURFResearchCloud) | Nederland | SURF-verwerkersovereenkomst |
| **Technische Universiteit Eindhoven, AI-gateway (Portkey)** | Stuurt de verzoeken voor je persoonlijke advies, de automatische controle van je berichten en, als je een foto stuurt, die foto en de beschrijving ervan naar AI-modellen onder de afspraken van de TU/e. De modellen zijn gpt-4o van OpenAI, gehost op Microsoft Azure in de EU-regio, met Anthropic Claude op Amazon Web Services in de EU als reserve | EU | Afspraken van de TU/e met Portkey, Microsoft en Amazon Web Services |
| **OpenAI Ireland Ltd.** | Zet spraakberichten om in tekst (Whisper) en maakt de gesproken versie van elk antwoord | EU (Ierland); VS voor verwerking | OpenAI DPA, EU SCCs, DPF |
| **Google LLC (Gmail)** | Verstuurt e-mail van het systeem: technische meldingen aan de onderzoeker, en **twee keer per maand een back-up van de onderzoeksdatabase** naar de hoofdonderzoeker. Die back-up **bevat wel jouw gegevens**, maar wordt versleuteld voordat hij de server verlaat, met een wachtwoord dat Google niet heeft — Google kan hem dus niet lezen | VS | Google DPA, SCCs, DPF |
| **Zippopotam.us** | Zet de eerste vier cijfers van je postcode om in globale kaartcoördinaten, zodat de assistent het weer bij jou kan opzoeken | VS | Publieke API, geen account; ontvangt alleen postcode + land |
| **Open-Meteo** | Geeft het weer terug voor die globale coördinaten | Duitsland (EU) | Publieke API, geen account; ontvangt alleen coördinaten, nooit je postcode of een identificator |
| **ENTSO-E** | Geeft de groothandelsprijs voor stroom in jouw land | EU (België) | Publieke API; ontvangt alleen een landcode — **geen persoonsgegevens** |
| **Cloudflare, Inc.** | Verzorgt het verkeer naar het corporatieportaal op `maihometools.com`. Dat portaal toont **statistieken berekend uit de antwoorden van deelnemers**, nooit je berichten, foto's of identificatoren | VS | Cloudflare DPA, SCCs, DPF |

**Niet meer in gebruik.** Tot augustus 2026 stonden hier ook **SendGrid (Twilio)** voor e-mail en
**Google Sheets** voor een kennisbank-lookup. Beide worden niet meer gebruikt: e-mail loopt nu via
Gmail (hierboven) en de Sheets-lookup is verwijderd. Ze staan hier alleen genoemd zodat wie een
eerdere versie heeft gelezen kan zien wat er veranderd is.

### Internationale doorgifte

Sommige verwerkers werken buiten de Europese Economische Ruimte. Doorgifte is beveiligd via EU-modelcontracten (SCCs) en/of het EU-VS Data Privacy Framework.

### Hoe lang we jouw gegevens bewaren

| Gegevens | Bewaartermijn |
|---|---|
| Antwoorden op de 17 vragen | Tot je intrekt, of tot het onderzoek eindigt ([NOG IN TE VULLEN]) |
| Chatgeschiedenis | Idem |
| Toestemmingsregistratie | Levensduur project, als bewijs van rechtsgrond |
| Moderatielogs | 12 maanden vanaf datum |
| Foto's die je stuurt, en de beschrijving daarvan | **14 dagen** in de technische uitvoeringslogs, daarna automatisch verwijderd. Het fotobestand staat versleuteld opgeslagen. `/delete` verwijdert het eerder (binnen ongeveer een kwartier). Blijft ook in je eigen Telegram-chat tot je hem daar verwijdert |
| Spraakberichten die je stuurt | Hetzelfde als foto's: **14 dagen**, versleuteld opgeslagen op hetzelfde deel van de schijf, en bereikt door `/delete` |
| Database-back-ups | Versleuteld, maximaal 6 maanden op aparte locatie |

Bij projecteinde worden identificeerbare gegevens verwijderd of volledig geanonimiseerd. Geanonimiseerde, geaggregeerde resultaten kunnen worden gepubliceerd.

### Jouw rechten

Je hebt het recht op:
- **Inzage** in wat we van jou hebben (Art. 15)
- **Rectificatie** van onjuiste gegevens (Art. 16)
- **Verwijdering** (Art. 17) — `/withdraw` in chat, of mail
- **Dataportabiliteit** (Art. 20)
- **Bezwaar** tegen specifiek gebruik (Art. 21)
- **Toestemming intrekken** op elk moment, zonder gevolgen voor jou (Art. 7(3))
- **Klacht indienen** bij de Autoriteit Persoonsgegevens

Mail `p.safaee@tue.nl` om een recht uit te oefenen. We reageren binnen één kalendermaand.

### Geautomatiseerde besluitvorming

Het persoonlijke advies wordt gegenereerd door een AI-model (gpt-4o, via de AI-gateway van de TU/e). Dit advies is **uitsluitend informatief** en heeft geen rechtsgevolgen of vergelijkbaar significante gevolgen voor jou. Het systeem neemt nooit beslissingen over toeslagen, diensten of toekenningen.

Stuur je een foto, dan schrijft een AI-model daar ook een beschrijving van (zie "Als je een foto stuurt"). Die beschrijving kan onjuist zijn — een model kan mensen verkeerd tellen of een voorwerp verkeerd lezen — en wordt alleen gebruikt om de tip te schrijven die je terugkrijgt. Er wordt nooit iets over jou mee beslist.

### Beveiliging

Gegevens staan op een server binnen de EU. Verbindingen zijn met TLS versleuteld. Toegang tot ruwe gegevens is beperkt tot de onderzoeker. Het systeem voert automatische contentmoderatie uit en weigert ongepaste verzoeken; weigeringen worden gelogd voor onderzoeks-ethische verantwoording.

---

## Document control

| Field | Value |
|---|---|
| Document version | 0.3 (draft) |
| Created | 2026-06-01 |
| Last updated | 2026-08-14 — added "The housing-association portal" / "Het portaal voor woningcorporaties" in both languages, disclosing a fourth purpose that participants were not previously told about, and stating plainly that the published figures are currently exact rather than rounded. Sub-processor tables rewritten against the live system: added Google/Gmail (which now carries encrypted database backups — the previous entry wrongly assured participants that operational e-mail contained none of their data), Zippopotam, Open-Meteo, ENTSO-E and Cloudflare; SendGrid and Google Sheets recorded as no longer used. 2026-08-08 — added "If you send a photo" / "Als je een foto stuurt" in both languages; updated the collection, sub-processor, retention and automated-decision sections accordingly |
| Author | Parsa Safaee |
| Review status | **Pending** — TU/e Privacy Office + Ethics Committee |
| Effective from | Not yet effective — do not link from bot until reviewed |
| Next review | Within 12 months of effective date, or upon material change |
| Open item | The in-bot consent text still does not mention photographs — `docs/DPIA.md` §11.2 |
