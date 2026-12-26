import unittest

import aml_review as aml


class ReviewTests(unittest.TestCase):
    def test_rejects_fabricated_total(self):
        context = aml.new_investigation_context()
        report = aml.build_offline_assessment(context)
        self.assertTrue(
            all(
                aml.validate_risk_assessment(
                    report, aml.REQUIRED_ANALYSIS_TOOLS, context
                ).values()
            )
        )
        report.findings[0].cash_credit_total_usd += 1
        with self.assertRaises(ValueError):
            aml.validate_risk_assessment(report, aml.REQUIRED_ANALYSIS_TOOLS, context)

    def test_stale_approval_cannot_authorize_new_revision(self):
        context = aml.new_investigation_context()
        context.analysis = aml.build_offline_assessment(context)
        context.analysis_revision = 1
        context.review_status = "PENDING_REVIEW"
        aml.record_human_review(
            context, "reviewer", "APPROVE_DRAFTING", "Verified evidence."
        )
        self.assertEqual(aml.require_drafting_allowed(context), context.analysis)
        context.analysis_revision += 1
        with self.assertRaises(RuntimeError):
            aml.require_drafting_allowed(context)


if __name__ == "__main__":
    unittest.main()
