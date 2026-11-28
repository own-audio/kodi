"""The sign-in screen: a QR code and a short code to approve on a phone."""
import os
import time

import pyqrcode
import xbmc
import xbmcgui

from . import api, profiles

ACTION_CLOSE = (9, 10, 13, 92)  # parent dir, previous menu, stop, back
CENTER = 0x00000002 | 0x00000004  # XBFONT_CENTER_X | XBFONT_CENTER_Y


def L(sid):
    return profiles.addon().getLocalizedString(sid)


class LinkWindow(xbmcgui.WindowDialog):
    """Built from code rather than a skin XML, so it looks the same in every skin.
    Coordinates are Kodi's default 1280x720 space."""

    def __init__(self):
        super(LinkWindow, self).__init__()
        self.cancelled = False
        media = os.path.join(profiles.addon().getAddonInfo("path"), "resources", "media")
        white = os.path.join(media, "white.png")
        self.addControl(xbmcgui.ControlImage(0, 0, 1280, 720, white, colorDiffuse="0xF2100E16"))
        self.addControl(xbmcgui.ControlLabel(0, 40, 1280, 50, L(30200), font="font30_title",
                                             textColor="0xFFFFFFFF", alignment=CENTER))
        self.qr = xbmcgui.ControlImage(490, 110, 300, 300, "", aspectRatio=0)
        self.addControl(self.qr)
        self.hint = xbmcgui.ControlLabel(0, 430, 1280, 40, "", font="font13",
                                         textColor="0xFF9A96A8", alignment=CENTER)
        self.addControl(self.hint)
        self.url = xbmcgui.ControlLabel(0, 470, 1280, 40, "", font="font13",
                                        textColor="0xFFFFFFFF", alignment=CENTER)
        self.addControl(self.url)
        self.code = xbmcgui.ControlLabel(0, 520, 1280, 80, "", font="font45",
                                         textColor="0xFF8F70FF", alignment=CENTER)
        self.addControl(self.code)
        self.status = xbmcgui.ControlLabel(0, 640, 1280, 40, "", font="font13",
                                           textColor="0xFF9A96A8", alignment=CENTER)
        self.addControl(self.status)

    def onAction(self, action):
        if action.getId() in ACTION_CLOSE:
            self.cancelled = True
            self.close()

    def show_code(self, user_code, verification_url, qr_path):
        self.qr.setImage(qr_path, False)
        if verification_url:
            self.hint.setLabel(L(30201))
            self.url.setLabel(verification_url.replace("https://", ""))
        else:
            self.hint.setLabel(L(30202))
        self.code.setLabel(user_code)

    def set_status(self, text):
        self.status.setLabel(text)


def _qr(code, link):
    """A fresh file per code: Kodi caches images by path."""
    folder = profiles.data_dir()
    for name in os.listdir(folder):
        if name.startswith("qr-"):
            try:
                os.remove(os.path.join(folder, name))
            except OSError:
                pass
    path = os.path.join(folder, "qr-%s.png" % code)
    pyqrcode.create(link, error="M").png(path, scale=10, quiet_zone=2)
    return path


def sign_in(server, device_name):
    """Shows the code until someone approves it. Returns the new profile or None."""
    monitor = xbmc.Monitor()
    win = LinkWindow()
    win.show()
    try:
        while not win.cancelled and not monitor.abortRequested():
            win.set_status(L(30203))
            start = api.device_start(server, device_name)
            code, url = start["user_code"], start.get("verification_uri") or ""
            full = start.get("verification_uri_complete") or ""
            win.show_code(code, url, _qr(code, full) if full else "")
            interval = max(2, int(start.get("interval", 5)))
            expires = time.time() + int(start.get("expires_in", 600))
            while not win.cancelled and time.time() < expires:
                left = int(expires - time.time())
                win.set_status(L(30204) % (left // 60, left % 60))
                if monitor.waitForAbort(interval):
                    return None
                if win.cancelled:
                    return None
                try:
                    status, tokens = api.device_poll(server, start["device_code"])
                except Exception:  # a network blip; try again next round
                    continue
                if status == "approved":
                    win.set_status(L(30205))
                    return api.profile_from_login(server, tokens)
                if status == "denied":
                    xbmcgui.Dialog().notification("own.audio", L(30206), xbmcgui.NOTIFICATION_WARNING)
                    return None
                if status == "expired":
                    break
                if status == "slow_down":
                    interval += 5
        return None
    finally:
        win.close()
        del win
