from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, main

from research_memory import LocalStore, OracleAgentMemorySession


class SessionTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.client = SimpleNamespace(
            _store=LocalStore(), create_thread=lambda **kwargs: None
        )

    def session(self, user="u", agent="a"):
        return OracleAgentMemorySession("thread", self.client, user, agent)

    async def test_reopen_order_and_deletion(self):
        turns = [{"role": "user", "content": str(n)} for n in range(3)]
        await self.session().add_items(turns[:2])
        resumed = self.session()
        await resumed.add_items(turns[2:])
        self.assertEqual(await resumed.get_items(), turns)
        self.assertEqual(await resumed.get_items(limit=1), turns[-1:])
        self.assertEqual(await resumed.get_items(limit=0), [])
        with self.assertRaises(ValueError):
            await resumed.get_items(limit=-1)
        self.assertEqual(await resumed.pop_item(), turns[-1])
        await resumed.clear_session()
        self.assertIsNone(await resumed.pop_item())

    async def test_scope_isolation(self):
        await self.session().add_items([{"role": "user", "content": "private"}])
        for other in [self.session(user="another"), self.session(agent="another")]:
            self.assertEqual(await other.get_items(), [])
            await other.clear_session()
        self.assertEqual(len(await self.session().get_items()), 1)


if __name__ == "__main__":
    main()
