import unittest
from content_analytics import normalize, analyse
from content_learning import learn
from content_planner import plan
class ContentLearningTests(unittest.TestCase):
    def row(self,day,title,fmt="reels",reach="1000",saves="20",shares="10",follows="5"):
        return {"date":day,"title":title,"format":fmt,"reach":reach,"saves":saves,"shares":shares,"follows":follows,"likes":"40","comments":"5"}
    def test_topic_and_local_time_are_linked(self):
        x=normalize(self.row("2026-12-20 18:30","Как перестать чувствовать вину"))
        self.assertEqual(x["topic"],"чувство вины")
        self.assertEqual(x["hour"],18)
        self.assertEqual(x["time_slot"],"18:00-20:00")
    def test_missing_metrics_stay_unknown(self):
        x=normalize({"date":"","title":"Личные границы","format":"карусель","reach":"","saves":""})
        self.assertIsNone(x["reach"]); self.assertIsNone(x["saves"])
        self.assertIn("reach",x["missing_metrics"])
    def test_learning_requires_minimum_sample(self):
        rows=[self.row(f"2026-12-{20+i} 18:00","Личные границы") for i in range(2)]
        result=learn(analyse(rows)["items"])
        self.assertEqual(result["dimensions"]["topic"]["личные границы"]["status"],"insufficient_data")
        rows.append(self.row("2026-12-22 18:00","Личные границы"))
        result=learn(analyse(rows)["items"])
        self.assertEqual(result["dimensions"]["topic"]["личные границы"]["status"],"evidence")
    def test_planner_does_not_claim_best_when_evidence_missing(self):
        result=plan({"dimensions":{"topic":{},"format":{},"time_slot":{}}})
        self.assertEqual(result["status"],"exploration_only")
        self.assertIsNone(result["recommendations"][0]["format"])
if __name__=="__main__": unittest.main()
