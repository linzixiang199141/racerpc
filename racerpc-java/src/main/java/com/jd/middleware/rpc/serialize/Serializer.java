package com.jd.middleware.rpc.serialize;

import com.jd.middleware.rpc.protocol.SerializeType;

/**
 * 序列化 SPI。
 */
public interface Serializer {

    byte[] serialize(Object obj) throws SerializeException;

    <T> T deserialize(byte[] bytes, Class<T> clazz) throws SerializeException;

    SerializeType type();
}
