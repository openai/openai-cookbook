from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, main
from unittest.mock import AsyncMock, patch

import register


class DesktopTests(IsolatedAsyncioTestCase):
    async def test_failure_removes_the_sandbox(self):
        with (
            patch.object(register, "AsyncDaytona") as client,
            patch.object(
                register, "fill_form", side_effect=RuntimeError("upload failed")
            ),
            self.assertRaisesRegex(RuntimeError, "upload failed"),
        ):
            daytona = AsyncMock()
            client.return_value.__aenter__.return_value = SimpleNamespace(v0=daytona)
            await register.run_desktop()
        daytona.create.assert_awaited_once()
        self.assertEqual(
            daytona.create.await_args.args[0].snapshot, register._DESKTOP_SNAPSHOT
        )
        daytona.delete.assert_awaited_once_with(daytona.create.return_value)
        client.return_value.__aexit__.assert_awaited_once()

    async def test_shortcuts_and_drag(self):
        desktop = SimpleNamespace(keyboard=AsyncMock(), mouse=AsyncMock())
        adapter = register.DaytonaAsyncComputer(SimpleNamespace(computer_use=desktop))
        await adapter.keypress(["Super", "ArrowDown"])
        desktop.keyboard.press.assert_awaited_once_with("down", ["cmd"])
        await adapter.drag([(1, 2), (3, 4), (5, 6)])
        self.assertEqual(desktop.mouse.drag.await_count, 2)
        desktop.mouse.drag.assert_awaited_with(3, 4, 5, 6)

    async def test_empty_screenshot_is_a_failure(self):
        capture = AsyncMock()
        capture.take_full_screen.return_value = SimpleNamespace(screenshot="")
        adapter = register.DaytonaAsyncComputer(
            SimpleNamespace(computer_use=SimpleNamespace(screenshot=capture))
        )
        with self.assertRaises(RuntimeError):
            await adapter.screenshot()


if __name__ == "__main__":
    main()
