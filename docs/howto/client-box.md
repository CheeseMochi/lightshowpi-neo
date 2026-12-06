# The client box page (for the neighbor)

A **client box** is a small Pi that switches some of the Christmas lights. It gets the show over Wi-Fi from the main Pi. This page shows whether the box is healthy and has a few buttons to fix common problems.

## Open the page

1. Join the same Wi-Fi as the box.
2. On your phone, open **http://piclient-neo.local:8000**. Use the box's own name if it's different. If `.local` doesn't work on your phone, use its IP address, e.g. `http://192.168.1.22:8000`.
3. Log in with the username and password Steve gave you.

The page checks the box every 5 seconds by itself, so there is no need to reload it.

## What the colors mean

| Banner | Meaning | What to do |
|--------|---------|------------|
| **Green: "Everything looks good"** | The box is getting the show and the lights are doing what they should. | Nothing. |
| **Amber: "Something needs a look"** | The lights may still work, but something isn't quite right (weak Wi-Fi, for example). | Read the amber item under **Checks** and try its suggestion. |
| **Red: "The lights need help"** | Something is stopping the lights. | Read the red item under **Checks**. If you're unsure, press **Restart lights program**. |
| **Red: "Can't reach the box"** | The page can't talk to the box. | Check the box is plugged in and its light is on. Wait a minute, then reload. |

Under **Checks**, problems come first, each with a suggestion. The checks that passed are folded into one line, "N checks OK". Tap it to see them.

The **Lights** card has one tile per light: **On** (yellow) or **Off**. A red "Switch is stuck on/off" badge means the switch inside the box isn't doing what the show asked. Tell Steve if you see one.

## The buttons

- **Restart lights program**: restarts the program that switches the lights. Try this first. It takes a few seconds.
- **Test the lights**: pick **Flash all** (every light blinks together) or **One at a time** (each light turns on in turn). The show pauses for about 10 seconds, then comes back by itself. Use it to check that every light still works.
- **Restart the box**: turns the box off and on again. It asks you first. It takes about 2 minutes, and the lights are off until it's back. Use it if restarting the lights program didn't help.

While a button is working, the banner turns blue ("Working on it…"). A message under the banner then shows whether it worked. If it says "That didn't work", it stays until you close it: read the reason and tell Steve. After **Restart the box**, the banner says "The box is restarting" until the box is back.

**Details for Steve** at the bottom is technical information for troubleshooting. You can ignore it.

## For Steve

- The page is the client Pi's own web UI. When `/api/health` reports `role: client`, every path on port 8000 shows it.
- Create the neighbor's account on the client with `python -m api.manage create-user <name> --role operator`. Operators can use only this page and change their own password.
- On the server, **Clients** in the admin dashboard lists the client Pis from Devices. Picking one opens the same page through the `/api/clients/{id}` proxy. This needs that client's key in `LSP_CLIENT_KEYS`.
