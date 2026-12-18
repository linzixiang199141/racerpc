package com.jd.middleware.rpc.cluster;

import com.jd.middleware.rpc.registry.InstanceInfo;

import java.util.List;

/**
 * 负载均衡 SPI。
 */
public interface LoadBalance {

    InstanceInfo select(List<InstanceInfo> invokers, Invocation invocation);

    String type();   // random | consistenthash | leastactive
}
