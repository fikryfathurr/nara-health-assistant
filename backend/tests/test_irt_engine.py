import unittest

from app.irt_engine import (
    IRT_ITEMS_20,
    compute_prior_theta,
    select_next_item,
    update_theta_and_stop,
)


class AdaptiveIrtEngineTests(unittest.TestCase):
    def test_free_text_does_not_change_numeric_prior(self):
        checkin = (6.0, 8.0, 2, 4)

        without_note = compute_prior_theta(*checkin)
        with_note = compute_prior_theta(*checkin, note_text="Saya stres, insomnia, dan burnout.")

        self.assertEqual(with_note, without_note)

    def test_selects_from_note_relevant_dimension(self):
        item = select_next_item(0.0, [], "Saya sulit fokus dan mudah lupa.")

        self.assertEqual(item["dim"], "Kelelahan Kognitif")

    def test_falls_back_to_other_dimensions_after_relevant_items_are_used(self):
        asked_ids = [
            item["id"]
            for item in IRT_ITEMS_20
            if item["dim"] == "Kelelahan Kognitif"
        ]

        item = select_next_item(0.0, asked_ids, "Saya sulit fokus.")

        self.assertNotIn(item["dim"], {"Kelelahan Kognitif"})

    def test_response_updates_theta_in_expected_direction(self):
        item_id = IRT_ITEMS_20[0]["id"]
        common = {
            "theta": 0.0,
            "se": 0.85,
            "step_count": 1,
            "item_id": item_id,
            "asked_ids": [],
            "min_items": 20,
        }

        low = update_theta_and_stop(response_0_to_4=0, **common)
        high = update_theta_and_stop(response_0_to_4=4, **common)

        self.assertLess(low["theta"], 0.0)
        self.assertGreater(high["theta"], 0.0)

    def test_stops_when_precision_threshold_is_met(self):
        item_id = IRT_ITEMS_20[0]["id"]
        result = update_theta_and_stop(
            theta=0.0,
            se=0.1,
            step_count=1,
            item_id=item_id,
            response_0_to_4=2,
            asked_ids=[],
            min_items=1,
        )

        self.assertTrue(result["should_stop"])
        self.assertEqual(result["stop_reason"], "precision_converged")
        self.assertIsNone(result["next_item"])

    def test_stops_on_stable_extreme_responses_across_dimensions(self):
        asked_items = IRT_ITEMS_20[:4]
        result = update_theta_and_stop(
            theta=-2.2,
            se=0.85,
            step_count=5,
            item_id=IRT_ITEMS_20[4]["id"],
            response_0_to_4=0,
            asked_ids=[item["id"] for item in asked_items],
            response_history=[0, 0, 0, 0],
            se_threshold=0.1,
        )

        self.assertTrue(result["should_stop"])
        self.assertEqual(result["stop_reason"], "response_pattern_stable")

    def test_does_not_stop_on_stable_extreme_responses_from_one_dimension(self):
        dimension_items = [
            item for item in IRT_ITEMS_20
            if item["dim"] == "Emotional Exhaustion"
        ]
        result = update_theta_and_stop(
            theta=-2.2,
            se=0.85,
            step_count=5,
            item_id=dimension_items[4]["id"],
            response_0_to_4=0,
            asked_ids=[item["id"] for item in dimension_items[:4]],
            response_history=[0, 0, 0, 0],
            se_threshold=0.1,
        )

        self.assertFalse(result["should_stop"])
        self.assertEqual(result["stop_reason"], "continue")

    def test_small_theta_change_alone_does_not_stop_session(self):
        items = IRT_ITEMS_20[:4]
        result = update_theta_and_stop(
            theta=items[3]["b"],
            se=0.85,
            step_count=4,
            item_id=items[3]["id"],
            response_0_to_4=2,
            asked_ids=[item["id"] for item in items[:3]],
        )

        self.assertFalse(result["should_stop"])
        self.assertEqual(result["stop_reason"], "continue")
        self.assertIsNotNone(result["next_item"])

    def test_stops_at_maximum_number_of_items(self):
        items = IRT_ITEMS_20[:3]
        result = update_theta_and_stop(
            theta=0.0,
            se=0.85,
            step_count=3,
            item_id=items[2]["id"],
            response_0_to_4=2,
            asked_ids=[item["id"] for item in items[:2]],
            min_items=1,
            max_items=3,
        )

        self.assertTrue(result["should_stop"])
        self.assertEqual(result["stop_reason"], "max_items_reached")
        self.assertEqual(result["saved_questions_pct"], 0)

    def test_rejects_unknown_item_and_out_of_range_response(self):
        with self.assertRaisesRegex(ValueError, "Unknown IRT item"):
            update_theta_and_stop(0.0, 0.85, 1, "unknown", 2, [])
        with self.assertRaisesRegex(ValueError, "integers from 0 to 4"):
            update_theta_and_stop(0.0, 0.85, 1, IRT_ITEMS_20[0]["id"], 5, [])


if __name__ == "__main__":
    unittest.main()
