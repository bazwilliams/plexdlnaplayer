import asyncio
import tempfile
import unittest
from unittest import mock

import plex.adapters as pa  # noqa: F401  (import first; dlna imports it back)
import plex.plexserver as ps
from settings import settings


class LinksTest(unittest.TestCase):
    """A renderer linked to several Plex Home profiles.

    Each profile has its own token and only lists players registered under
    it, so a renderer linked to one profile was invisible to the others.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._old_path = settings.config_path
        settings.config_path = self.tmp.name

    def tearDown(self):
        settings.config_path = self._old_path
        self.tmp.cleanup()

    def tokens(self, uuid="u1"):
        return [(link["token"], link["user"]) for link in settings.get_links_for_uuid(uuid)]

    def test_a_link_from_before_multiple_links_still_counts(self):
        settings.set_token_for_uuid("u1", "old")
        self.assertEqual(self.tokens(), [("old", None)])
        self.assertEqual(settings.get_token_for_uuid("u1"), "old")

    def test_a_second_profile_is_added_alongside(self):
        settings.set_token_for_uuid("u1", "old")
        settings.add_link_for_uuid("u1", "louise-tok", "Louise")
        self.assertEqual(self.tokens(), [("old", None), ("louise-tok", "Louise")])

    def test_relinking_a_profile_replaces_its_token(self):
        settings.add_link_for_uuid("u1", "a", "Louise")
        settings.add_link_for_uuid("u1", "b", "Barry")
        settings.add_link_for_uuid("u1", "c", "Louise")
        self.assertEqual(self.tokens(), [("b", "Barry"), ("c", "Louise")])

    def test_naming_a_link_keeps_the_others(self):
        settings.set_token_for_uuid("u1", "old")
        settings.add_link_for_uuid("u1", "new", "Barry")
        settings.name_link_for_uuid("u1", "old", "Barry")
        self.assertEqual(self.tokens(), [("old", "Barry"), ("new", "Barry")])

    def test_links_do_not_lose_other_device_data(self):
        settings.save_dlna_name_alias("u1", "Living Room")
        settings.add_link_for_uuid("u1", "a", "Louise")
        self.assertEqual(settings.load_data()["u1"]["alias"], "Living Room")

    def test_registers_under_every_linked_profile(self):
        settings.set_token_for_uuid("u1", "old")
        settings.add_link_for_uuid("u1", "louise-tok", "Louise")
        put = mock.Mock(side_effect=lambda *a, **k: asyncio.sleep(0))
        adapter = pa.PlexDlnaAdapter.__new__(pa.PlexDlnaAdapter)
        adapter.dlna = mock.Mock(uuid="u1", model="Plex DLNA Player", name="Amp")
        with mock.patch.object(settings, "host_ip", "10.0.0.2"), \
                mock.patch.object(pa.g, "http", mock.Mock(put=put)):
            asyncio.run(adapter.update_plex_tv_connection())
        urls = sorted(call.args[0] for call in put.call_args_list)
        self.assertEqual(urls, ["https://plex.tv/devices/u1?X-Plex-Token=louise-tok",
                                "https://plex.tv/devices/u1?X-Plex-Token=old"])

    def test_one_failing_registration_does_not_stop_the_others(self):
        settings.add_link_for_uuid("u1", "bad", "Barry")
        settings.add_link_for_uuid("u1", "good", "Louise")
        done = []

        async def put(url, **kwargs):
            if "bad" in url:
                raise OSError("plex.tv unreachable")
            done.append(url)

        adapter = pa.PlexDlnaAdapter.__new__(pa.PlexDlnaAdapter)
        adapter.dlna = mock.Mock(uuid="u1", model="Plex DLNA Player", name="Amp")
        with mock.patch.object(settings, "host_ip", "10.0.0.2"), \
                mock.patch.object(pa.g, "http", mock.Mock(put=put)):
            asyncio.run(adapter.update_plex_tv_connection())
        self.assertEqual(done, ["https://plex.tv/devices/u1?X-Plex-Token=good"])

    def test_a_linked_renderer_still_offers_a_pin(self):
        settings.add_link_for_uuid("u1", "tok", "Barry")
        device = mock.Mock(uuid="u1")
        device.name = "Amp"
        captured = {}

        def render(template, context):
            captured.update(context)
            return "page"

        with mock.patch.object(ps, "devices", [device]), \
                mock.patch.object(ps, "guess_host_ip"), \
                mock.patch.object(ps.pin_login, "get_pin", mock.AsyncMock(return_value=("ABCD", "42"))), \
                mock.patch.object(ps.templates, "TemplateResponse", side_effect=render):
            asyncio.run(ps.link_page(mock.Mock()))
        row = captured["devices"][0]
        self.assertEqual((row["pin"], row["users"]), ("ABCD", ["Barry"]))


if __name__ == "__main__":
    unittest.main()
