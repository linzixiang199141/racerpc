"""Wire 信封编解码：与 Java WireEnvelopeCodec / Go wire 语义一致。

业务参数本身是 protobuf 消息，每个参数 SerializeToString 后填入 RpcRequestWire.arguments，
proto 全限定名填入 parameter_type_names，供对端还原。
"""
from rpc import wire_pb2
from google.protobuf import message as _pb_message


def _full_name(msg):
    return msg.DESCRIPTOR.full_name


def build_request(service_key, method_name, args):
    """args: list of proto.Message。返回 bytes（RpcRequestWire 序列化）。"""
    w = wire_pb2.RpcRequestWire(service_key=service_key, method_name=method_name)
    for a in args:
        if a is None:
            w.parameter_type_names.append("")
            w.arguments.append(b"")
            continue
        w.parameter_type_names.append(_full_name(a))
        w.arguments.append(a.SerializeToString())
    return w.SerializeToString()


class ParsedRequest:
    def __init__(self, service_key, method_name, param_types, param_bytes):
        self.service_key = service_key
        self.method_name = method_name
        self.param_types = param_types
        self.param_bytes = param_bytes


def parse_request(body):
    w = wire_pb2.RpcRequestWire()
    w.ParseFromString(body)
    return ParsedRequest(w.service_key, w.method_name,
                         list(w.parameter_type_names), list(w.arguments))


def build_response(value=None):
    w = wire_pb2.RpcResponseWire()
    if value is not None:
        w.value = value.SerializeToString()
        w.value_type_name = _full_name(value)
    return w.SerializeToString()


def build_error_response(code, message):
    """构造错误响应。code 必须为 errcode 合法码，否则回落 UNKNOWN（防漂移）。"""
    from racerpc import errcode
    if not errcode.is_valid(code):
        code = errcode.UNKNOWN
    w = wire_pb2.RpcResponseWire(has_error=True, error_code=code, error_message=message)
    return w.SerializeToString()


class ParsedResponse:
    def __init__(self, has_error, error_code, error_message, value_bytes, value_type_name):
        self.has_error = has_error
        self.error_code = error_code
        self.error_message = error_message
        self.value_bytes = value_bytes
        self.value_type_name = value_type_name


def parse_response(body):
    w = wire_pb2.RpcResponseWire()
    w.ParseFromString(body)
    return ParsedResponse(w.has_error, w.error_code, w.error_message,
                          w.value, w.value_type_name)
