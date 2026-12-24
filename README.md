# My Assistant

Reminders, shopping search, saved messages and price watching, for Windows and Android.

- **Windows:** open `Start Assistant.bat` (needs Python 3). Your tasks and searches are saved in `assistant_data.json`, which is never uploaded.
- **Android 8 or newer:** download `MyAssistant.apk` from Releases and open it on the phone.

## For whoever works on it

- Windows tests: `python -m unittest test_core test_cheapest test_watch test_sites test_messages`
- Build the phone app: `python phone/build.py`, with a JDK, Android build tools and platform in `~/android-tools`.
- `phone/test/parity.py` checks that both versions follow the same rules.
- The signing key, `~/android-tools/my-assistant.keystore`, is not in this project. Without it, phone updates cannot be installed over the old version.
