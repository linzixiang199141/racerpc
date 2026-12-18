'use strict';

// Wire envelope 编解码，与 Java WireEnvelopeCodec / Go wire / Python wire 语义一致。
// 用 protobufjs 动态加载 wire.proto，避免静态生成。

const path = require('node:path');
const protobuf = require('protobufjs');

const root = protobuf.loadSync(path.join(__dirname, '..', 'proto', 'rpc', 'wire.proto'));
const RpcRequestWire = root.lookupType('rpc.RpcRequestWire');
const RpcResponseWire = root.lookupType('rpc.RpcResponseWire');

// 取 proto.Message 的全限定名。protobufjs 的 Message 实例有 .$type.fullName
function fullName(msg) {
  if (msg && msg.$type && msg.$type.fullName) {
    // protobufjs fullName 以 '.' 开头，如 '.demo.EchoReq'，去掉前导点与 Java/Go 对齐
    const n = msg.$type.fullName;
    return n.startsWith('.') ? n.slice(1) : n;
  }
  throw new Error('cannot resolve proto full name from message');
}

// args: array of proto.Message（protobufjs 实例）
function buildRequest(serviceKey, methodName, args) {
  const paramTypeNames = [];
  const argumentsBytes = [];
  for (const a of args || []) {
    paramTypeNames.push(fullName(a));
    const err = a.$type.verify(a);
    if (err) throw new Error('verify arg failed: ' + err);
    argumentsBytes.push(a.$type.encode(a).finish());
  }
  const wire = RpcRequestWire.create({
    serviceKey,
    methodName,
    parameterTypeNames: paramTypeNames,
    arguments: argumentsBytes,
  });
  return RpcRequestWire.encode(wire).finish();
}

function parseRequest(body) {
  const wire = RpcRequestWire.decode(body);
  const obj = RpcRequestWire.toObject(wire, { bytes: Array });
  return {
    serviceKey: obj.serviceKey,
    methodName: obj.methodName,
    paramTypes: obj.parameterTypeNames,
    paramBytes: obj.arguments, // array of Uint8Array
  };
}

// value: proto.Message
function buildResponse(value) {
  const valueBytes = value.$type.encode(value).finish();
  const wire = RpcResponseWire.create({
    hasError: false,
    value: valueBytes,
    valueTypeName: fullName(value),
  });
  return RpcResponseWire.encode(wire).finish();
}

function buildErrorResponse(code, message) {
  // code 必须为 errcode 合法码，否则回落 UNKNOWN（防漂移）。
  const errcode = require('../errcode/errcode');
  if (!errcode.isValid(code)) {
    code = errcode.UNKNOWN;
  }
  const wire = RpcResponseWire.create({
    hasError: true,
    errorCode: code,
    errorMessage: message,
  });
  return RpcResponseWire.encode(wire).finish();
}

function parseResponse(body) {
  const wire = RpcResponseWire.decode(body);
  const obj = RpcResponseWire.toObject(wire, { bytes: Uint8Array });
  return {
    hasError: obj.hasError,
    errorCode: obj.errorCode,
    errorMessage: obj.errorMessage,
    valueBytes: obj.value,       // Uint8Array
    valueTypeName: obj.valueTypeName,
  };
}

module.exports = {
  RpcRequestWire,
  RpcResponseWire,
  fullName,
  buildRequest, parseRequest,
  buildResponse, buildErrorResponse, parseResponse,
};
