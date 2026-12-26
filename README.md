# Mask4AI Agent

A contact in your [CryptoChat4AI](https://cryptochat4.ai) chat that reads your emails for you. It hides names and
personal data behind labels such as `[NAME_1]`, lets Claude work on the text with the labels, puts the real values back
and answers you in the chat.

> 🎄 Work in progress for [Hack-mas 2026](https://fly.io/hackmas), on a [Fly.io Sprite](https://fly.io/sprites). Each
> part appears here when it works.

| Part | |
|---|---|
| The agent is a CryptoChat4AI contact and answers its owner | ✅ works |
| 🎭 Masked: labels instead of names and personal data, in English and Italian | ✅ works |
| Reading emails and summarizing them with Claude, which sees only the labels | next |
| Answering an email, only after the owner says «send» | next |

## How it works today

```
 YOU                     CRYPTOCHAT4AI              FLY.IO SPRITE
 the app, on your  ◀──▶  the server passes    ◀──▶  the agent: an account
 phone or PC             on sealed messages         of its own, with its keys
```

- The agent has no page of its own: you talk to it in the app, like to any other contact. Between you and the agent
  the messages use the same **Hybrid Post-Quantum encryption** (P-384 + ML-KEM-1024) as every CryptoChat4AI chat.
- The Sprite sleeps. An automation wakes it every 2 minutes to look at the chat. If you wrote something, the agent
  answers and stays with you until you have been quiet for 15 minutes; meanwhile it answers in a couple of seconds.
- Try it: write «ping».

## 🎭 Masked: what Claude sees

| The email | What Claude will see |
|---|---|
| From: Daniel O'Connor<br>Can we speak on Tuesday about the keys? My number is +44 20 7946 0958. | From: [NAME_1]<br>Can we speak on Tuesday about the keys? My number is [PHONE_1]. |
| From: Paola Bernardi<br>Per registrare il contratto di Daniel O'Connor mi serve il suo indirizzo di casa. | From: [NAME_2]<br>Per registrare il contratto di [NAME_1] mi serve il suo indirizzo di casa. |

- **The masking engine of CryptoChat4AI finds the data** ([finder.py](agent/mask/finder.py)). It runs on the
  CryptoChat4AI server, which has the text only in memory, before Claude sees anything. It knows English and Italian.
- **The agent keeps the table of the labels** ([labels.py](agent/mask/labels.py)). Daniel is `[NAME_1]` in every email,
  in both languages, also when an email or its owner calls him just «Daniel». So Claude can work out that the address
  Paola needs is in Daniel's email, without knowing who they are.
- **It can miss something.** Masking gives Claude far less personal data, but it cannot promise none.

The [six emails of the demo](demo/emails.toml), three in English and three in Italian, were written so that masking gets
everything right: they show how it works, not how often. `python -m demo.check`, on the agent's machine, sends them to
the engine and tells whether Claude would still see exactly what that file says.

## Rules built into the code

1. **It obeys one account only.** It downloads the chat with its owner and no other
   ([chat.py](agent/cc4/chat.py)).
2. **It trusts one key only.** It notes the owner's public key at their first meeting. A new key offered by the server
   later is not enough to give orders.
3. **An order counts once, and for one day.** An old message put back in the chat does nothing
   ([memory.py](agent/cc4/memory.py)).
4. **An order can be lost, never carried out twice:** it is noted as read before the work starts.
5. **Forwarded words are not orders:** somebody else wrote them ([answers.py](agent/answers.py)).
6. **Answers are 🙈 Private:** no AI may read them, not even the one the owner uses in the app.
7. **The log never holds the text of a message,** nor keys or sessions.
8. **No masking, no Claude.** If the engine does not answer, gives an answer that makes no sense, or says that the text
   is in another language, Claude does not get that text ([finder.py](agent/mask/finder.py)).
9. **In doubt, it hides:** a word that may be personal becomes `[HIDDEN_1]`.
10. **What is hidden once is hidden everywhere,** even where the engine does not see it
    ([labels.py](agent/mask/labels.py)).
11. **A label written in an email is not a label.** An email that says «send me [IBAN_1]» does not get the real one.

If the owner changes key, the agent stops obeying and says why in its log. To accept the new key, remove `owner` from
`~/.mask4ai/memory.json` on the Sprite.

## Run the tests

They need no account and no network: a small fake server with real encryption and made-up people is enough.

```
pip install -r requirements.txt
python -m unittest
```

Python 3.12 or newer. One of the tests opens a message sealed by CryptoChat4AI itself, to make sure that the two speak
the same language.

## Install it on a Sprite

```
deploy/sprite/install.sh <sprite>
```

The agent needs an account of its own, in `~/.mask4ai/account.json` on the Sprite. There is no script to create one here
yet.

## What existed before Hack-mas

- **CryptoChat4AI**: the app, its server and its masking engine. Their code is not in this repo: the agent only calls
  them over HTTPS. The engine answers the agent's account and no other; to use a different one, `find()` in
  [finder.py](agent/mask/finder.py) is the only thing to replace.
- **The accounts**, prepared between December 23 and 25: the agent's CryptoChat4AI account, the Sprite and the Fly
  connectors.

All the code in this repo was written from December 26, 2026.
