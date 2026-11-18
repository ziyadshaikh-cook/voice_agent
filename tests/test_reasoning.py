from src.reasoning import parse_tool_call


def test_parse_tool_call_valid_json():
    response = '{"tool": "get_current_time", "argument": ""}'
    tool, arg = parse_tool_call(response)
    assert tool == "get_current_time"
    assert arg == ""


def test_parse_tool_call_calculate_with_argument():
    response = '{"tool": "calculate", "argument": "12 * 8"}'
    tool, arg = parse_tool_call(response)
    assert tool == "calculate"
    assert arg == "12 * 8"


def test_parse_tool_call_plain_text_is_not_a_tool_call():
    response = "The capital of France is Paris."
    tool, arg = parse_tool_call(response)
    assert tool is None
    assert arg is None


def test_parse_tool_call_malformed_json_is_not_a_tool_call():
    response = "{tool: get_current_time}"
    tool, arg = parse_tool_call(response)
    assert tool is None
    assert arg is None


def test_parse_tool_call_missing_argument_field_defaults_to_empty_string():
    response = '{"tool": "get_current_time"}'
    tool, arg = parse_tool_call(response)
    assert tool == "get_current_time"
    assert arg == ""


def test_parse_tool_call_trailing_comma_from_real_model_output():
    response = '{"tool": "get_current_time",}'
    tool, arg = parse_tool_call(response)
    assert tool == "get_current_time"
    assert arg == ""


def test_parse_tool_call_extracts_json_surrounded_by_extra_text():
    response = 'Sure, one moment. {"tool": "calculate", "argument": "7 * 8"} Here you go.'
    tool, arg = parse_tool_call(response)
    assert tool == "calculate"
    assert arg == "7 * 8"


def test_parse_tool_call_non_string_input_is_not_a_tool_call():
    tool, arg = parse_tool_call(None)
    assert tool is None
    assert arg is None