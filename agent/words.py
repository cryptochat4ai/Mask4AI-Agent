"""The words that the agent understands by itself, and those that it says. Everything else is for Claude."""

import re

# What the owner can write -> what the agent does, and the language it answers in (None: the same as before)
COMMANDS = {
    "ping": ("ping", None),
    "help": ("help", "en"),
    "aiuto": ("help", "it"),
    "show": ("show", "en"),
    "vedi": ("show", "it"),
    "yes": ("yes", "en"),
    "sì": ("yes", "it"),
    "si": ("yes", "it"),
    "ok": ("yes", None),
    "no": ("no", None),
    "send": ("send", "en"),
    "send it": ("send", "en"),
    "invia": ("send", "it"),
    "inviala": ("send", "it"),
    "manda": ("send", "it"),
    "mandala": ("send", "it"),
    "review on": ("review on", "en"),
    "review off": ("review off", "en"),
    "controllo sì": ("review on", "it"),
    "controllo si": ("review on", "it"),
    "controllo no": ("review off", "it"),
}

# Common words: enough to tell the language of a request, most times
_COMMON = {
    "en": """
        about address and any are at by call can did do does emails for from give has have how is it last latest more
        much my need needs new news not number of on or our pay phone please read reply said say says send should
        summarize summary tell thank thanks that the their there they this to today tomorrow want wants was were what
        when where which who whose why will with would write yes yesterday you your
    """,
    "it": """
        ai al alla alle anche che chi chiama chiede ci come con cosa da dal dalla dammi dei del della delle deve devi
        devo di dice dimmi domani dopo dove e è ecco fammi gli grazie ha hanno ho ieri il indirizzo la le leggi lo ma
        mi mia mio nel nella non novità numero nuova nuove oggi per perché più può quale quali quando quanti quanto
        questa questo riassumi riassunto rispondi scrivi se sì sono sta su sul sulla telefono ti tra tutte tutti ultima
        ultime un una vuole
    """,
}


# What people write around a command
_BEFORE = re.compile(r"^((ok|okay|yes|great|perfect|sì|si|va bene|bene|perfetto),? )+")
_AFTER = re.compile(r"(,? (please|now|thanks|thank you|pure|ora|adesso|grazie|per favore))+$")


def plain(text: str) -> str:
    """Without capitals, quotes, punctuation and kind words around: «Ok, send it please!» is send it."""
    said = " ".join(text.casefold().split()).strip("«»\"'").rstrip(" .!?…")
    return _BEFORE.sub("", _AFTER.sub("", said))


def language_of(request: str) -> str | None:
    """The language to answer in, or None when the request is too short to tell."""
    words = set(re.findall(r"[^\W\d_]+", request.casefold()))
    english, italian = (len(words.intersection(common.split())) for common in _COMMON.values())
    return None if english == italian else "en" if english > italian else "it"


LINE = "─" * 12  # what is between two of these is what leaves

# *crypto54* is one of the animated faces of CryptoChat4AI: it types with big glasses on
_ENGLISH = {
    "wait": "*crypto54* One moment: I am reading your emails.",
    "help": """\
I read your emails for you. Ask me what you like, in English or Italian:
- Summarize today's emails
- What does Paola need?
- Reply to Daniel: yes, Tuesday at 10 is fine
I read those of the last {days} days, {most} at most. A reply leaves only when you write «send».

🎭 Masked: Claude does the work, but it sees labels such as [NAME_1] instead of names and personal data.

- «show»: what Claude saw
- «review on»: I ask you before Claude sees anything
- «review off»: I ask Claude at once""",
    "footer": """\
🎭 Masked: names and personal data hidden from Claude: {hidden}. Something can slip through: «show» to check.""",
    "review": """\
🎭 Masked: nothing has gone to Claude yet.
New emails: {emails}
Names and personal data hidden: {hidden}
Hidden because in doubt: {doubts}

Do I ask Claude? «yes», «no», or «show» to read what it would see.""",
    "no doubts": "none",
    "saw": "🎭 Masked: this is what Claude saw.",
    "would see": "🎭 Masked: this is what Claude would see. Do I ask it? «yes» or «no»",
    "no new emails": "(No new emails: Claude already had the others.)",
    "you": "You",
    "left out": "⚠️ Not read, because I could not mask it: «{subject}», from {sender}",
    "draft": """\
✉️ Draft: nothing has left yet.
To: {address}
It answers «{subject}», from {sender}
{line}
{text}
{line}
{what_now}""",
    "to send": "«send» to send it just like this, «no» to throw it away, or tell me what to change.",
    "not named": "⚠️ Claude chose this email: check that {sender} is who you mean.",
    "from other emails": "⚠️ It has data from other emails: {data}",
    "which one": "This name writes from more than one address. Which email do I answer? Write its number.\n{emails}",
    "one of them": "{number}. «{subject}», from {sender}, {address}",
    "nobody": """\
I did not find the email to answer. I can reply to one person at a time, if they wrote in the last {days} days.""",
    "unknown label": "Claude wrote a label that I do not know, {label}: I cannot send this. Ask me again.",
    "sent": "✅ Sent to {sender}, {address}",
    "already sent": "✅ It has already left, for {sender}, {address}. There is no other draft.",
    "not sent": "⚠️ Not sent: Nightmail says no ({why}). Try again with «send», or throw it away with «no».",
    "taken for spam": """\
⚠️ Not sent: the filter of Nightmail took this reply for spam. Do not send the same text again: it would be refused \
again, and refusals count against your account. Tell me what to change, or throw it away with «no».""",
    "perhaps sent": "⚠️ I do not know if it left: Nightmail does not answer. Write «send» again, it cannot leave twice.",
    "INBOUND_RECIPIENTS_CHANGED": "that email wants its answers at another address",
    "no draft": """\
There is no draft to send. After a while without messages I forget everything, drafts too: ask me again.""",
    "say send": "To send the draft, write «send».",
    "dropped": "OK, I threw the draft away: nothing has left.",
    "nothing to show": "Claude has not seen anything yet in this conversation.",
    "nothing to confirm": "There is nothing waiting for a «yes» or a «no».",
    "stopped": "OK, nothing went to Claude.",
    "review on": "From now on I ask you before Claude sees anything.",
    "review off": "From now on I ask Claude at once. With «show» you can always check what it saw.",
    "forwarded": "Somebody else wrote this, so I do nothing with it. Write to me yourself.",
    "not masked": "I can mask English and Italian only, up to 6,000 characters. Claude did not get this message.",
    "no engine": "The masking engine does not answer. Without it nothing goes to Claude: try again in a few minutes.",
    "no inbox": "I cannot read your emails now: try again in a few minutes.",
    "no answer": "Claude does not answer now: try again in a few minutes.",
    "declined": "Claude did not want to answer this one.",
    "trouble": "Something went wrong and I stopped: try again, or look at my log.",
}

_ITALIAN = {
    "wait": "*crypto54* Un momento: leggo le tue email.",
    "help": """\
Leggo le email per te. Chiedimi quello che vuoi, in italiano o in inglese:
- Riassumi le email di oggi
- Di cosa ha bisogno Paola?
- Rispondi a Daniel: sì, martedì alle 10 va bene
Leggo quelle degli ultimi {days} giorni, {most} al massimo. Una risposta parte solo quando scrivi «invia».

🎭 Mascherato: il lavoro lo fa Claude, ma al posto di nomi e dati personali vede etichette come [NAME_1].

- «vedi»: cosa ha visto Claude
- «controllo sì»: prima di mostrare qualcosa a Claude chiedo a te
- «controllo no»: chiedo subito a Claude""",
    "footer": """\
🎭 Mascherato: nomi e dati personali nascosti a Claude: {hidden}. Può sfuggire qualcosa: «vedi» per controllare.""",
    "review": """\
🎭 Mascherato: a Claude non è ancora andato niente.
Email nuove: {emails}
Nomi e dati personali nascosti: {hidden}
Nascosti nel dubbio: {doubts}

Chiedo a Claude? «sì», «no», oppure «vedi» per leggere cosa vedrebbe.""",
    "no doubts": "nessuno",
    "saw": "🎭 Mascherato: ecco cosa ha visto Claude.",
    "would see": "🎭 Mascherato: ecco cosa vedrebbe Claude. Glielo chiedo? «sì» o «no»",
    "no new emails": "(Nessuna email nuova: le altre Claude le aveva già.)",
    "you": "Tu",
    "left out": "⚠️ Non letta, perché non sono riuscito a mascherarla: «{subject}», di {sender}",
    "draft": """\
✉️ Bozza: non è ancora partito niente.
A: {address}
Risponde a «{subject}», di {sender}
{line}
{text}
{line}
{what_now}""",
    "to send": "«invia» per mandarla così com'è, «no» per buttarla, oppure dimmi che cosa cambiare.",
    "not named": "⚠️ Questa email l'ha scelta Claude: controlla che {sender} sia la persona giusta.",
    "from other emails": "⚠️ Contiene dati di altre email: {data}",
    "which one": "Questo nome scrive da più di un indirizzo. A quale email rispondo? Scrivi il numero.\n{emails}",
    "one of them": "{number}. «{subject}», di {sender}, {address}",
    "nobody": """\
Non ho trovato l'email a cui rispondere. Posso rispondere a una persona alla volta, se ha scritto negli ultimi {days} \
giorni.""",
    "unknown label": "Claude ha scritto un'etichetta che non conosco, {label}: così non posso mandarla. Richiedimela.",
    "sent": "✅ Mandata a {sender}, {address}",
    "already sent": "✅ È già partita, per {sender}, {address}. Non ci sono altre bozze.",
    "not sent": "⚠️ Non è partita: Nightmail dice di no ({why}). Riprova con «invia», o buttala con «no».",
    "taken for spam": """\
⚠️ Non è partita: il filtro di Nightmail ha preso questa risposta per spam. Non rimandare lo stesso testo: verrebbe \
rifiutato ancora, e i rifiuti pesano sul tuo account. Dimmi che cosa cambiare, o buttala con «no».""",
    "perhaps sent": "⚠️ Non so se è partita: Nightmail non risponde. Scrivi ancora «invia», non può partire due volte.",
    "INBOUND_RECIPIENTS_CHANGED": "quell'email vuole le risposte a un altro indirizzo",
    "no draft": """\
Non c'è nessuna bozza da mandare. Dopo un po' di silenzio dimentico tutto, anche le bozze: richiedimela.""",
    "say send": "Per mandare la bozza scrivi «invia».",
    "dropped": "Va bene, ho buttato la bozza: non è partito niente.",
    "nothing to show": "In questa conversazione Claude non ha ancora visto niente.",
    "nothing to confirm": "Non c'è niente che aspetta un «sì» o un «no».",
    "stopped": "Va bene, a Claude non è andato niente.",
    "review on": "Da adesso, prima di mostrare qualcosa a Claude chiedo a te.",
    "review off": "Da adesso chiedo subito a Claude. Con «vedi» puoi sempre controllare cosa ha visto.",
    "forwarded": "Questo l'ha scritto qualcun altro, quindi non ci faccio niente. Scrivimi tu.",
    "not masked": "So mascherare solo italiano e inglese, fino a 6.000 caratteri: a Claude questo non è andato.",
    "no engine": "Il mascheramento non risponde. Senza, a Claude non va niente: riprova tra qualche minuto.",
    "no inbox": "Adesso non riesco a leggere le tue email: riprova tra qualche minuto.",
    "no answer": "Adesso Claude non risponde: riprova tra qualche minuto.",
    "declined": "A questa richiesta Claude non ha voluto rispondere.",
    "trouble": "Qualcosa è andato storto e mi sono fermato: riprova, oppure guarda il mio log.",
}

WORDS = {"en": _ENGLISH, "it": _ITALIAN}
