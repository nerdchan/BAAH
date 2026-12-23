"""Run with python -m unittest discover -s tests -p test_cafe.py."""
from datetime import datetime, timedelta
import unittest
from unittest.mock import call, patch

import cv2
import numpy as np

from define_actions import FlowActionGroup, action_id2obj, flowitem_id2obj
from modules import utils
from modules.AllTask.InCafe import (InCafe as cafe, InviteStudent as invite, TimedTouch as timed,
                                    InviteDialog as dialog)
from modules.AllTask.Task import Task
from modules.configs.defaultSettings import defaultUserDict


class CafeTests(unittest.TestCase):
    def setUp(self):
        self.cfg = {k: v["d"] for k, v in defaultUserDict.items() if k.startswith("CAFE")}
        self.cfg.update(CAFE_INVITE_SAME_NAME_DELAY=True, PIC_PATH="DATA/assets")
        self.enter_patch(patch.object(cafe.config, "userconfigdict", self.cfg))
        self.momo = self.enter_patch(patch.object(invite, "momotalk_title", return_value="POPUP_MOMOTALK"))
        self.events = []
        self.room = 1
        self.second = True
        self.enter_patch(patch.object(cafe, "match", side_effect=lambda *a, **kw:
                         (self.second, (180, 110), 0.99 if self.room == 1 else 0.93)))
        self.enter_patch(patch.object(cafe, "click", side_effect=self.click))
        self.enter_patch(patch.object(Task, "clear_popup"))
        self.enter_patch(patch.object(Task, "has_popup", return_value=False))
        self.enter_patch(patch.object(Task, "run_until", side_effect=lambda act, done, **kw: done()))
        self.enter_patch(patch.object(cafe.Page, "is_page", return_value=True))
        self.touch = self.enter_patch(patch.object(cafe, "TouchHead"))
        self.touch.return_value.status = Task.STATUS_SUCCESS
        self.touch.return_value.run.side_effect = lambda: self.events.append(("pat", self.room))
        self.enter_patch(patch.object(cafe.InviteStudent, "run", autospec=True, side_effect=self.invite))
        self.buy = self.enter_patch(patch.object(cafe, "BuyTicket"))
        self.buy.return_value.status = Task.STATUS_SUCCESS
        self.buy.return_value.run.side_effect = lambda: self.events.append(("buy", self.room))

    def enter_patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def click(self, pos, **kw):
        if pos in ((180, 110), (140, 104)):
            self.room = 3 - self.room
        return True

    def invite(self, task):
        self.events.append(("invite", self.room, task.stuind, task.buy_ticket_used))
        task.status = Task.STATUS_SUCCESS

    def test_pat_before_any_invite_and_after_each_ticket(self):
        self.cfg.update(CAFE1_BUY_INVITE_TICKET=True, CAFE2_BUY_INVITE_TICKET=True)
        self.assertTrue(cafe.InCafe().visit_rooms())
        self.assertEqual(self.events, [
            ("pat", 1), ("pat", 2), ("invite", 1, 0, False), ("pat", 1),
            ("buy", 1), ("invite", 1, 2, True), ("pat", 1),
            ("invite", 2, 1, False), ("pat", 2),
            ("buy", 2), ("invite", 2, 3, True), ("pat", 2)])

    def test_single_room(self):
        self.second = False
        self.assertTrue(cafe.InCafe().visit_rooms())
        self.assertEqual(self.events, [("pat", 1), ("invite", 1, 0, False), ("pat", 1)])

    def test_touch_only_never_collects_or_invites(self):
        self.cfg.update(CAFE_COLLECT=True, CAFE_TOUCH=False, CAFE1_BUY_INVITE_TICKET=True)
        with patch.object(cafe, "CollectPower") as collect:
            visit = cafe.InCafe(touch_only=True)
            visit.on_run()
            collect.assert_not_called()
        self.assertEqual(visit.status, Task.STATUS_SUCCESS)
        self.assertEqual(self.events, [("pat", 1), ("pat", 2)])

    def test_no_invites_when_switch_fails(self):
        with patch.object(cafe, "click"):
            self.assertFalse(cafe.InCafe().visit_rooms())
        self.assertEqual(self.events, [("pat", 1)])

    def test_failed_return_cannot_spend_room_one_ticket_in_room_two(self):
        self.cfg.update(CAFE1_BUY_INVITE_TICKET=True)
        with patch.object(cafe, "click", side_effect=lambda *args, **kw:
                          self.click(*args, **kw) if self.room == 1 else False):
            self.assertFalse(cafe.InCafe().visit_rooms())
        self.assertEqual(self.events, [("pat", 1), ("pat", 2)])

    def test_room_two_only(self):
        self.cfg.update(CAFE1_INVITE_SEQ=0, CAFE2_INVITE_SEQ=4)
        self.assertTrue(cafe.InCafe().visit_rooms())
        self.assertEqual(self.events, [("pat", 1), ("pat", 2), ("invite", 2, 3, False), ("pat", 2)])

    def test_legacy_order(self):
        self.cfg["CAFE_TOUCH_BEFORE_INVITE"] = False
        self.assertTrue(cafe.InCafe().visit_rooms())
        self.assertEqual(self.events, [("pat", 1), ("invite", 1, 0, False), ("pat", 1),
                                       ("pat", 2), ("invite", 2, 1, False), ("pat", 2)])

    def test_failed_touch_stops_before_tickets(self):
        self.touch.return_value.status = Task.STATUS_ERROR
        self.assertFalse(cafe.InCafe().visit_rooms())
        self.assertEqual(self.events, [("pat", 1)])

    def test_failed_invite_no_extra_pat(self):
        self.second = False
        with patch.object(cafe, "InviteStudent") as failed:
            failed.return_value.status = Task.STATUS_ERROR
            cafe.InCafe().visit_rooms()
        self.assertEqual(self.events, [("pat", 1)])

    def test_replacement_dialog_preserves_position_for_both_ticket_types(self):
        for paid in (False, True):
            with patch.object(invite, "ScrollSelect") as select, patch.object(invite, "click"), \
                    patch.object(invite, "match", side_effect=lambda path: "MOMOTALK" in path):
                task = invite.InviteStudent(2, buy_ticket_used=paid)
                task.on_run()
                self.assertEqual(task.status, Task.STATUS_SUCCESS)
                self.assertEqual([c.args[0] for c in select.call_args_list], [2])

    def test_confirmation_timeout_does_not_report_success(self):
        with patch.object(invite, "ScrollSelect"), patch.object(invite, "click"), \
                patch.object(invite, "match", return_value=True):
            task = invite.InviteStudent(1)
            task.on_run()
            self.assertEqual(task.status, Task.STATUS_ERROR)

    def test_consecutive_dialogs_do_not_change_student(self):
        def run_until(act, done, **kw):
            for _ in range(3):
                if done():
                    return True
                act()
            return False

        with patch.object(invite, "ScrollSelect") as select, patch.object(invite, "click") as click, \
                patch.object(invite, "match", side_effect=[True, False]), \
                patch.object(Task, "run_until", side_effect=run_until):
            task = invite.InviteStudent(3)
            task.on_run()
            self.assertEqual(task.status, Task.STATUS_SUCCESS)
            self.assertEqual(click.call_count, 2)
            self.assertEqual([c.args[0] for c in select.call_args_list], [3])

    def test_jp_starting_in_second_cafe(self):
        self.cfg.update(SERVER_TYPE="PC_EXE_JP")
        self.room = 2
        with patch.object(cafe, "current_room", side_effect=lambda image: self.room), \
                patch.object(cafe, "get_screenshot_cv_data"):
            self.assertTrue(cafe.InCafe().visit_rooms())
        self.assertEqual(self.events, [("pat", 1), ("pat", 2), ("invite", 1, 0, False),
                                       ("pat", 1), ("invite", 2, 1, False), ("pat", 2)])

    def test_jp_uncertain_room_does_not_invite(self):
        self.cfg.update(SERVER_TYPE="JP")
        with patch.object(cafe, "current_room", return_value=None), \
                patch.object(cafe, "get_screenshot_cv_data"):
            self.assertFalse(cafe.InCafe().visit_rooms())
        self.assertEqual(self.events, [("pat", 1)])

    def jp_clicks(self, kind, both=True, ready=True, cooldown=False, closed=True):
        self.cfg.update(SERVER_TYPE="PC_EXE_JP")
        task = invite.InviteStudent(1, both_rooms_touched=both)
        self.momo.side_effect = [True, True, not closed]
        with patch.object(invite, "click", return_value=True) as click, \
                patch.object(invite, "get_screenshot_cv_data"), patch.object(task, "scroll_right_up"), \
                patch.object(invite, "invite_row_ready", return_value=ready), \
                patch.object(invite, "invitation_cooling_down", return_value=cooldown), \
                patch.object(invite, "match", side_effect=[(True, (766, 505), 1), (True, (512, 504), 1)]), \
                patch.object(invite, "invitation_kind", return_value=kind):
            task.on_run()
        return task.status, [c.args[0] for c in click.call_args_list]

    def test_jp_known_dialogs_keep_position_and_confirm_once(self):
        for kind in dialog.InviteKind:
            with self.subTest(kind=kind):
                self.assertEqual(self.jp_clicks(kind), (Task.STATUS_SUCCESS,
                                 [(850, 652), (770, 303), (766, 505)]))

    def test_jp_no_transfer_until_both_pats_completed(self):
        for kind in (dialog.InviteKind.TRANSFER, dialog.InviteKind.TRANSFER_CHANGE):
            self.assertEqual(self.jp_clicks(kind, both=False),
                             (Task.STATUS_ERROR, [(850, 652), (770, 303)]))

    def test_jp_no_fallback_or_blind_confirmation(self):
        self.assertEqual(self.jp_clicks(None), (Task.STATUS_ERROR, [(850, 652), (770, 303)]))
        self.assertEqual(self.jp_clicks(None, ready=False), (Task.STATUS_ERROR, [(850, 652)]))
        self.assertEqual(self.jp_clicks(None, cooldown=True), (Task.STATUS_ERROR, []))
        self.assertEqual(self.jp_clicks(dialog.InviteKind.NORMAL, closed=False),
                         (Task.STATUS_ERROR, [(850, 652), (770, 303), (766, 505)]))

    def test_fanhexie_only_for_cn(self):
        with patch.object(utils, "match", side_effect=lambda path: "FANHEXIE" in path) as match:
            self.cfg["SERVER_TYPE"] = "PC_EXE_JP"
            self.assertIsNone(utils.momotalk_title())
            self.assertEqual(match.call_count, 1)
            self.cfg["SERVER_TYPE"] = "CN"
            self.assertEqual(utils.momotalk_title(), "POPUP_MOMOTALK_FANHEXIE")


class DialogTests(unittest.TestCase):
    def setUp(self):
        self.frame = np.full((720, 1280, 3), 240, np.uint8)

    def test_jp_room_number_is_the_destination(self):
        with patch.object(dialog, "_line", side_effect=["1号店に移動", "2号店に移動", "号店に移動"]):
            self.assertEqual([dialog.current_room(self.frame) for _ in range(3)], [2, 1, None])

    def test_jp_cross_cafe_layouts(self):
        # Use the repository's Japanese title and a synthetic arrow, no account screenshots.
        title = cv2.imread("DATA/assets_jp/POPUP/POPUP_CAFE_REPLACE.png")
        h, w = title.shape[:2]
        self.frame[143:143+h, 640-w//2:640-w//2+w] = title
        self.frame[186:191, 480:800] = (70, 235, 252)
        self.assertEqual(dialog.invitation_kind(self.frame), dialog.InviteKind.TRANSFER)
        cv2.arrowedLine(self.frame, (622, 339), (657, 339), (70, 235, 252), 10)
        self.assertEqual(dialog.invitation_kind(self.frame), dialog.InviteKind.TRANSFER_CHANGE)
        with patch.object(dialog, "dialog_title", return_value="衣装替え"):
            self.assertEqual(dialog.invitation_kind(self.frame), dialog.InviteKind.CHANGE)

    def test_jp_notice_needs_invitation_text(self):
        with patch.object(dialog, "dialog_title", return_value="通知"), \
                patch.object(dialog, "_line", side_effect=["ヒナ(ドレス)をカフェに招待します。", "購入しますか?"]):
            self.assertEqual(dialog.invitation_kind(self.frame), dialog.InviteKind.NORMAL)
            self.assertIsNone(dialog.invitation_kind(self.frame))

    def test_jp_row_requires_first_and_target_button(self):
        self.frame[283:323, 705:835] = (245, 215, 115)
        self.assertFalse(dialog.invite_row_ready(self.frame, 1))
        self.frame[205:245, 705:835] = (245, 215, 115)
        self.assertTrue(dialog.invite_row_ready(self.frame, 1))
        self.assertFalse(dialog.invite_row_ready(self.frame, 2))
        self.assertFalse(dialog.invite_row_ready(self.frame, 5))


class TimedTests(unittest.TestCase):
    def test_flow_round_trip_and_wait(self):
        item = flowitem_id2obj["do_action_f"].return_copy()
        action = action_id2obj["timed_cafe_touch_a"].return_copy()
        action.action_params[0].param_value = "12:05，09:00,12:05,08:59"
        item.inner_func_objs = [action]
        saved = FlowActionGroup([item]).to_json_dict()
        flow = FlowActionGroup().load_from_dict(saved)
        self.assertEqual(flow.to_json_dict(), saved)
        clock = datetime(2026, 3, 1, 9, 0, 15)
        def advance(seconds):
            nonlocal clock
            clock += timedelta(seconds=seconds)
        with patch.object(timed, "datetime") as dt, patch.object(timed, "sleep", advance), \
                patch.object(timed, "InCafe") as visit, patch("define_actions.define_flow_items.screenshot"):
            dt.now.side_effect = lambda: clock
            visit.return_value.status = visit.return_value.STATUS_SUCCESS
            self.assertTrue(flow.run_flow())
            self.assertEqual(visit.call_args_list, [call(touch_only=True)] * 2)
            self.assertEqual(clock, datetime(2026, 3, 1, 12, 5))

    def test_invalid_times(self):
        for invalid in ("", "09:00,24:00", "12:60", "1:5", "10:00,"):
            with self.assertRaises(ValueError):
                timed.touch_times(invalid, datetime.now())
