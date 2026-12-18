package com.jd.middleware.rpc.registry;

import com.jd.middleware.rpc.protocol.ConsistencyLevel;

/**
 * 订阅选项。
 */
public class SubscribeOptions {

    private ConsistencyLevel consistencyLevel = ConsistencyLevel.AP;

    public ConsistencyLevel getConsistencyLevel() { return consistencyLevel; }
    public SubscribeOptions setConsistencyLevel(ConsistencyLevel level) { this.consistencyLevel = level; return this; }

    public static SubscribeOptions defaultInstance() {
        return new SubscribeOptions();
    }
}
