package com.jd.middleware.rpc.transport.grpc;

import com.jd.middleware.rpc.transport.ProviderProtocol;

public final class StandardGrpcProtocol implements ProviderProtocol {
    @Override
    public Listener createListener() {
        return new StandardGrpcListener();
    }
}
