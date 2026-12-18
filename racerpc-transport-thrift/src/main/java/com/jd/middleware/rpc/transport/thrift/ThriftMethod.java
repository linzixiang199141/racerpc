package com.jd.middleware.rpc.transport.thrift;

import com.jd.middleware.rpc.protocol.SerializeType;
import java.lang.annotation.*;

/** Exposes a unary Java method under the same method name in a Thrift service. */
@Retention(RetentionPolicy.RUNTIME)
@Target(ElementType.METHOD)
public @interface ThriftMethod {
    Class<? extends ThriftMethodCodec> value();

    /** Encoding of the internal RpcServer envelope. Clients only see Thrift. */
    SerializeType envelope() default SerializeType.HESSIAN2;
}
