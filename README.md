# Mask4AI Agent

A contact in your [CryptoChat4AI](https://cryptochat4.ai) chat that reads your emails for you. It hides names and
personal data behind labels such as `[NAME_1]`, lets Claude work on the text with the labels, puts the real values back
and answers you in the chat.

> 🎄 Work in progress for [Hack-mas 2026](https://fly.io/hackmas), on a [Fly.io Sprite](https://fly.io/sprites). Each
> part appears here when it works.

| Part | |
|---|---|
| The agent is a CryptoChat4AI contact and answers its owner | ✅ works |
| 🎭 Masked: labels instead of names and personal data | next |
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
  them over HTTPS.
- **The accounts**, prepared between December 23 and 25: the agent's CryptoChat4AI account, the Sprite and the Fly
  connectors.

All the code in this repo was written from December 26, 2026.
