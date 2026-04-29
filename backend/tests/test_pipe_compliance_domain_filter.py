from backend.services.agents.pipe.sub.review.compliance import _filter_domain_mismatch


def test_keeps_gas_rule_on_nonstandard_layer_with_object_evidence():
    violations = [
        {
            "equipment_id": "6FC",
            "reference_rule": "가스계량기는 화기와 2 m 이상의 거리를 두고 설치한다.",
        }
    ]
    evidence = {
        "6FC": {
            "handle": "6FC",
            "layer": "L6",
            "type": "가스계량기",
            "material": "UNKNOWN",
        }
    }

    assert _filter_domain_mismatch(violations, evidence) == violations


def test_drops_gas_rule_on_nonstandard_layer_without_gas_evidence():
    violations = [
        {
            "equipment_id": "6FC",
            "reference_rule": "가스계량기는 화기와 2 m 이상의 거리를 두고 설치한다.",
        }
    ]
    evidence = {
        "6FC": {
            "handle": "6FC",
            "layer": "L6",
            "type": "VALVE",
            "material": "UNKNOWN",
        }
    }

    assert _filter_domain_mismatch(violations, evidence) == []


def test_domain_filter_keeps_legacy_layer_map_behavior():
    violations = [
        {
            "equipment_id": "6FC",
            "reference_rule": "가스계량기는 화기와 2 m 이상의 거리를 두고 설치한다.",
        }
    ]

    assert _filter_domain_mismatch(violations, {"6FC": "GAS"}) == violations
    assert _filter_domain_mismatch(violations, {"6FC": "L6"}) == []
