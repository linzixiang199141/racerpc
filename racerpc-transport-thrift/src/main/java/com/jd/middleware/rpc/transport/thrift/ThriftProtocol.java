package com.jd.middleware.rpc.transport.thrift;

import com.jd.middleware.rpc.transport.ProviderProtocol;

public final class ThriftProtocol implements ProviderProtocol {
    @Override
    public Listener createListener() {
        return new ThriftListener();
    }
}
