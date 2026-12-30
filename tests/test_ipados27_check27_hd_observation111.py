# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Exercise the HD observation guards with synthetic counts and window identities."""
import ast
import operator
from pathlib import Path
import re
import unittest


APP = Path(__file__).resolve().parents[1] / "tools/tb321fu-check27"
SOURCE = (APP / "Check27HDPlay.m").read_text()


def section(start, stop="\n}"):
    a = SOURCE.index(start)
    return SOURCE[a:SOURCE.index(stop, a)]


def guard(start):
    """Interpret just the comparisons/booleans of a real, side-effect-free guard."""
    expr = section(start).split("return ", 1)[1].split(";", 1)[0]
    expr = re.sub(r"!(?!=)", " not ", expr.replace("&&", " and ").replace("||", " or "))
    tree = ast.parse(" ".join(expr.split()), mode="eval").body
    comparisons = {ast.Eq: operator.eq, ast.Gt: operator.gt, ast.GtE: operator.ge,
                   ast.NotEq: operator.ne, ast.Lt: operator.lt, ast.LtE: operator.le}

    def read(n, values):
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, (ast.Name, ast.Attribute)):
            return values[ast.unparse(n)]
        if isinstance(n, ast.BoolOp):
            return (all if isinstance(n.op, ast.And) else any)(read(v, values) for v in n.values)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            return not read(n.operand, values)
        if isinstance(n, ast.Compare) and len(n.ops) == 1:
            return comparisons[type(n.ops[0])](read(n.left, values), read(n.comparators[0], values))
        raise AssertionError(ast.dump(n))

    return lambda **values: read(tree, values)


class Observation(unittest.TestCase):
    def test_partial_and_complete(self):
        allow = guard("static BOOL allowAnswer108(")
        for assigned in range(32):
            for received in {0, max(0, assigned-1), assigned, assigned+1, 30, 31}:
                for confirmed in {0, max(0, assigned-1), assigned, assigned+1, 29, 30, 31}:
                    for answer in (-1, 0, 1, 2, 3, 4):
                        actual = allow(assigned=assigned, received=received, confirmed=confirmed,
                                       answer=answer, HDCount108=30)
                        complete = received == assigned == confirmed == 30
                        valid = 0 < assigned <= received <= 30 and confirmed <= assigned
                        self.assertEqual(actual, complete if answer == 0 else valid and answer in (1, 2, 3),
                                         (assigned, received, confirmed, answer))
        words = section("static NSArray<NSString *> *answers108(")
        self.assertIn('if (assigned == 1) return @[@"全段连续", @"只见静图", @"未见画面", @"无法确认"]', words)
        self.assertIn('return @[@"全段连续", @"片段变化", @"卡顿或无图", @"无法确认"]', words)

    def test_original_scene_only(self):
        same = guard("- (BOOL)ownsAnswerWindow:")
        owner, window, scene = object(), object(), object()
        base = {"window": window, "_window": window, "scene": scene, "window.windowScene": scene,
                "window.rootViewController": owner, "self": owner, "window.hidden": False,
                "window.alpha": 1., "self.presentedViewController": None}
        self.assertTrue(same(**base))
        for key, wrong in (("window", None), ("_window", object()), ("scene", None),
                           ("window.windowScene", object()), ("window.rootViewController", object()),
                           ("window.hidden", True), ("window.alpha", .98),
                           ("self.presentedViewController", object())):
            self.assertFalse(same(**{**base, key: wrong}), key)
        self.assertIn("UIWindowScene *scene = _scene", section("- (BOOL)ownsAnswerWindow:"))

    def test_before_after_hold_and_drain_are_different(self):
        tick = section("- (void)tick:")
        self.assertLess(tick.index("target >= _next"), tick.index("job.acknowledged = HDCount108;"))
        self.assertLess(tick.index("CACurrentMediaTime() - _last >= interval108"),
                        tick.index("job.acknowledged = HDCount108;"))
        finish = section("- (void)finish:")
        self.assertLess(finish.index("_answerConfirmed = job.acknowledged"), finish.index("[_link invalidate]"))
        self.assertIn("_answerClip = _assigned && [self visible]", finish)
        self.assertIn("status != PreviewHDOK", section("- (void)startWorker:"))
        self.assertNotIn("PreviewHDOK", section("static BOOL allowAnswer108("))
        self.assertNotIn("observed108", tick + section("- (void)startWorker:") + finish)

    def test_single_manual_write(self):
        controls, answer = section("- (void)controls"), section("- (void)observed:")
        self.assertIn("setEnabled:allowAnswer108(_received, _assigned, _answerConfirmed,", controls)
        self.assertIn("playableIndex && !self.run && _answerClip ==", controls)
        self.assertIn("[self ownsAnswerWindow:self.viewIfLoaded.window]", controls)
        self.assertEqual(SOURCE.count("observed108[clip] ="), 1)
        write = answer.index("observed108[clip] = answers108(_assigned)")
        for token in ("sender != _observation", "sender.hidden", "!sender.enabled", "active108 || self.run",
                      "_answerClip !=", "observed108[clip]", "![self ownsAnswerWindow:window]",
                      "sender.window != window", "!window.isKeyWindow", "UISceneActivationStateForegroundActive",
                      "!allowAnswer108(_received, _assigned, _answerConfirmed, answer)"):
            self.assertLess(answer.index(token), write, token)
        self.assertIn("_answerClip = 0;", answer.split("UISceneActivationStateForegroundActive")[1].split("return;")[0])
        for start in ("- (void)inactive {", "- (void)selected {", "- (void)toggle {"):
            self.assertIn("_answerClip = 0;", section(start))
        for start in ("- (void)sceneWillResignActive:", "- (void)sceneDidEnterBackground:",
                      "- (void)sceneDidDisconnect:"):
            self.assertIn("inactive]", section(start))


if __name__ == "__main__":
    unittest.main()
