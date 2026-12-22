import unittest
import finder


class Guard(unittest.TestCase):
    def test_guard(self):
        self.assertTrue(finder.hand_take_without_hands(dict(take="r_point", hands={})))
        self.assertTrue(finder.hand_take_without_hands(dict(take="h7/l_turn_take2", hands={})))
        self.assertTrue(finder.hand_take_without_hands(dict(take="both_palms", hands={})))
        self.assertFalse(finder.hand_take_without_hands(dict(take="r_point", hands={"right": 1})))
        self.assertFalse(finder.hand_take_without_hands(dict(take="ref", hands={})))
        self.assertFalse(finder.hand_take_without_hands(dict(take="none_look", hands={})))


if __name__ == "__main__":
    unittest.main()
