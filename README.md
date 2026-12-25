# My Assistant

Reminders, shopping search, saved messages and price watching, for Windows and Android.

- **Windows:** download `MyAssistantSetup.exe` from Releases and open it. Nothing else needs to be installed. Saved tasks and searches stay on your computer and are never uploaded.
- **Android 8 or newer:** download `MyAssistant.apk` from Releases and open it on the phone.

The Inbox page reads Gmail with an app password that you create, and saves replies as drafts. It cannot send or delete email.

## For whoever works on it

- Windows tests: `python -m unittest test_core test_cheapest test_watch test_sites test_messages`
- Build the Windows installer: `python pc/build.py`. It packs the app together with a copy of Python.
- Build the phone app: `python phone/build.py`, with a JDK, Android build tools and platform in `~/android-tools`.
- `phone/test/parity.py` and `parity_mail.py` check that both versions follow the same rules.
- The signing key, `~/android-tools/my-assistant.keystore`, is not in this project. Without it, phone updates cannot be installed over the old version.
