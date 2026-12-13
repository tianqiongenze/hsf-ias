"""gh-green 持久化（P1）：告警/工单写入口（台账内）。"""
from gh_common import db


def insert_alert(rule_code, device_code, metric, trig_value, park_code):
    return db.execute(
        "INSERT INTO gh_biz.alert_record(rule_code,device_code,metric,trig_value,park_code)"
        " VALUES (%s,%s,%s,%s,%s)",
        (rule_code, device_code, metric, trig_value, park_code))
