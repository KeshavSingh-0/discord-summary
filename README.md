# Discord digest

A private Discord bot that reads the servers you add it to and DMs you a digest every 3 hours:

- **Action items**: requests, questions and deadlines aimed at you or your role
- **Involving you**: replies, mentions and conversations you took part in
- **What's new**: decisions, announcements and events relevant to you

Each item links to the messages behind it. Claude judges relevance per server from your roles, your
staff permissions and any notes you add.

## Which servers it can read

**The bot only reads servers it has been added to, and adding a bot takes the Manage Server permission.**
Joining a server yourself doesn't let your bot in. For each server, you can:

1. **Add it yourself** if you have Manage Server there.
2. **Ask an admin** to open your invite link. It asks only for View Channels and Read Message History.
3. **Follow announcement channels** (the *Follow* button) into a server of your own that has the bot.
   This works without an admin, but covers only announcement channels.

Scripts that log in as your own account ("self-bots") would get around this, but they break Discord's
terms and can get your account banned, so this project doesn't support them.

## Setup

You need Python 3.11 or newer.

1. In the [Discord Developer Portal](https://discord.com/developers/applications), create an application.
   Under **Bot**, reset and copy the token, and turn on **Message Content Intent**.
2. Invite the bot, with your Application ID in place of `APP_ID`:

   ```
   https://discord.com/oauth2/authorize?client_id=APP_ID&scope=bot%20applications.commands&permissions=66560
   ```

   For other people to use this link, **Public Bot** must be on. The bot ignores servers you aren't in.
3. Install and configure:

   ```
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   cp .env.example .env                    # fill in the token, your user ID and an Anthropic API key
   cp profile.example.toml profile.toml    # optional: tell it about yourself
   ```

   On your own machine you can sign in with `ant auth login` instead of setting `ANTHROPIC_API_KEY`
   ([ant CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)).
4. Run it:

   ```
   .venv/bin/python -m digest
   ```

The first digest covers the last 3 hours and arrives right away. If it doesn't, check that your DMs are
open for a server you share with the bot.

The bot must stay running, so use an always-on machine such as a small VPS or a Raspberry Pi. After
downtime, it catches up from where it stopped.

## Commands

Send these in your DM with the bot. It answers only you.

- `/digest`: send a digest now
- `/status`: list covered servers, and channels you can see but the bot can't

## Good to know

- **Privacy.** New messages from channels you can see are sent to the Anthropic API. Tell the admins of
  servers you add it to. Only read positions are saved to disk (`data/state.json`), not messages.
- **It never reads channels you can't see**, even if the bot has access.
- **Private threads** are read only if you are in them and the bot is too.
- **Cost** grows with message volume. `MODEL=claude-sonnet-5-6` or `MODEL=claude-haiku-5-5` in `.env` is
  cheaper than the default, `claude-opus-5-6`. You can also ignore noisy servers and channels in `profile.toml`.
- **Data retention.** `claude-opus-5-6` requires 30-day data retention on your Anthropic account.
- Images and files are listed by name, not read.

## Tests

```
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```
