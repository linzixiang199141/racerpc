package com.jd.middleware.rpc.governance.consumer;

import com.jd.middleware.rpc.RpcException;
import java.lang.reflect.Method;

/** Local business fallback on the synchronous caller thread. Arguments may be empty. */
@FunctionalInterface
public interface RpcFallback {
    Object recover(Method method, Object[] arguments, RpcException cause) throws Throwable;
}
