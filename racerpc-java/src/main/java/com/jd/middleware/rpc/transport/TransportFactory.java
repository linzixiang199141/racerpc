package com.jd.middleware.rpc.transport;

import com.jd.middleware.rpc.registry.InstanceInfo;

import java.util.function.Consumer;

/**
 * 传输层工厂 SPI。按配置创建 native/grpc 实现。
 */
public interface TransportFactory {

    Transport createClient(InstanceInfo instance);

    TransportServer createServer(int port);

    String type();   // native | grpc
}
