# inReach delivery setup: Twilio to device

What this gives you: the daily ONELINE forecast arrives on your inReach as a text message, automatically, from a cron job. No phone signal needed at camp.

How it works: a consumer inReach cannot receive messages from an address it hasn't messaged first. So the device sends one message to a Twilio phone number, Garmin's relay opens a reply thread, and the gateway sends forecasts as replies on that thread. Total setup is about 15 minutes. Do it at home with the inReach in view of the sky.

---

## Part 1: Twilio account and number (10 minutes)

1. Go to twilio.com and create an account. A trial account works for testing but can only text verified numbers; upgrade to a paid account before the trip. Cost is roughly $1.15/month for the number plus $0.008 per SMS.

2. In the Twilio Console, go to **Phone Numbers > Manage > Buy a number**. Filter by country United States, capabilities SMS. Buy one. Any number is fine.

3. Still in the Console, go to **Account > API keys & tokens** (or the Console home page). You need three values:
   - **Account SID** (starts with `AC`)
   - **Auth Token** (click to reveal)
   - **Your Twilio phone number**, in E.164 format, like `+13105551234`

4. On the machine that will run ThunderWatch (your droplet), put these in the environment. For a persistent setup, add to `~/.bashrc` or a file the cron job sources:

   ```
   export TWILIO_SID="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
   export TWILIO_TOKEN="your_auth_token"
   export TWILIO_NUMBER="+13105551234"
   ```

   Then `source ~/.bashrc`.

5. Confirm the gateway sees them:

   ```
   cd ~/thunderwatch
   python3 inreach_gateway.py status
   ```

   Should print `credentials: present`. If it says absent, the variables aren't exported in that shell.

---

## Part 2: Prime the thread from the inReach (5 minutes)

6. On the inReach, or in the Garmin Messenger / Explore app paired to it, compose a new message to the Twilio number as the recipient. Message body: `SUB`. Send it.

   The device needs sky. Delivery takes 1 to 10 minutes depending on satellite geometry.

7. Confirm it arrived. In the Twilio Console, **Monitor > Logs > Messaging** shows inbound messages. You'll see one from a number that is NOT your inReach; it's Garmin's relay gateway. That relay number is what the gateway will reply to.

8. Register the route:

   ```
   python3 inreach_gateway.py register --label bud
   ```

   Output: `route 'bud' -> +1xxxxxxxxxx registered`. That number is saved to `runs/inreach_routes.json`.

   If it says no inbound message found, the SUB hasn't arrived yet. Wait and rerun.

---

## Part 3: Test (2 minutes)

9. Send a test:

   ```
   python3 inreach_gateway.py send --label bud --text "gateway test"
   ```

   Output: `sent 12 chars -> +1xxx sid SMxxxx`. The message should appear on the inReach within a few minutes.

10. If the device doesn't receive it but Twilio shows the send succeeded, the Garmin reply window has probably expired (see limits below). Send SUB again from the device and re-register.

---

## Part 4: Automate the daily oneline

11. Manual delivery of a forecast:

    ```
    python3 daily_report.py examples/hswp_late_d3.gpx 2026-09-13T05:00 \
      --pace-factor 0.70 --climb-factor 0.62 --descent-factor 0.90 \
      --utc-offset -7 --units km --send-inreach bud
    ```

    This generates the full report and sends only the ONELINE to the device.

12. Cron for the trip. Edit with `crontab -e`. Cron doesn't read `.bashrc`, so set the variables in the crontab or source a file. Example for a Saturday 1800 PDT run delivering Sunday's forecast (droplet in UTC, so 0100 Sunday UTC):

    ```
    TWILIO_SID=ACxxxxxxxx
    TWILIO_TOKEN=xxxxxxxx
    TWILIO_NUMBER=+13105551234
    0 1 13 9 * cd /home/you/thunderwatch && python3 daily_report.py examples/hswp_late_d3.gpx 2026-09-13T05:00 --pace-factor 0.70 --climb-factor 0.62 --descent-factor 0.90 --utc-offset -7 --units km --send-inreach bud >> runs/cron.log 2>&1
    ```

    One line per day you want delivered. Check `runs/cron.log` after the first run fires.

13. Tier-change alerts, if you're running `alert_monitor.py` on the same box, use the same route: `--send-inreach bud`. Those bypass the 10-minute rate limit automatically.

---

## Limits to know

- **Reply window.** Garmin keeps the reply thread open for a few weeks, not indefinitely. Send SUB from the device at the start of every trip. The gateway warns when a route is more than 14 days old.

- **Message credits.** Each fragment delivered to the device costs one message on your inReach plan. The oneline is 60 to 85 characters, one fragment. The gateway enforces 160 characters and splits on sentence boundaries if something longer gets through.

- **Rate limit.** One scheduled send per 10 minutes per route. Tier alerts use `--force`.

- **inReach addresses don't work.** `yourname@inreach.garmin.com` only accepts messages from other inReach devices. The gateway rejects those targets with an explanation so you don't send into a void.

- **Trial accounts.** Twilio trial mode prepends "Sent from your Twilio trial account" to every message, eating your character budget, and can only send to numbers you've verified in the console. Upgrade before relying on it.

---

## Checklist for tomorrow

- [ ] Twilio number bought, three variables exported on the droplet
- [ ] `inreach_gateway.py status` shows credentials present
- [ ] SUB sent from the inReach, arrived in Twilio logs
- [ ] `register --label bud` succeeded
- [ ] Test message received on the device
- [ ] Cron lines added for Sat and Sun evenings
- [ ] Device plan has message credits

---

## Part 5: On-demand forecasts from the device

Once the route is registered, the device can request forecasts instead of
waiting for cron. `inreach_ondemand.py` polls the Twilio inbox for commands
from the registered device and replies on the same thread.

Commands (case-insensitive):

    WX           oneline for the next trip day, 1 fragment
    WX 2         compact report, 1-2 fragments
    WX 3         full inReach report, 2-3 fragments
    WX SUN       oneline for a named day (FRI/SAT/SUN, D1/D2/D3, or date)
    WX SUN 3     named day at a detail level
    NOW          current cells and lightning around the route, 1 fragment
    ALL          onelines for every remaining day, one fragment each
    HELP         command list

Trip definition: `runs/trip.json` (days, route files, start times, factors).

Cron entry, every 5 minutes for the trip window:

    */5 * 11-14 9 * cd /home/you/thunderwatch && python3 inreach_ondemand.py poll --label bud >> runs/ondemand.log 2>&1

Test without credentials or a device:

    python3 inreach_ondemand.py simulate --label bud --text "WX SUN 3"

Each reply fragment costs one inReach message credit; WX 3 on a busy day
is three. Send WX for the cheap answer and WX 3 only when it matters.
