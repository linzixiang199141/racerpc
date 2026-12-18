package com.jd.middleware.rpc.example;

import com.jd.middleware.rpc.core.DefaultContextMapper;
import com.jd.middleware.rpc.core.RpcClient;
import com.jd.middleware.rpc.core.RpcRequest;
import com.jd.middleware.rpc.core.RpcServer;
import com.jd.middleware.rpc.core.ServiceKeyUtil;
import com.jd.middleware.rpc.core.StreamSender;
import com.jd.middleware.rpc.core.StreamService;
import com.jd.middleware.rpc.example.api.HelloService;
import com.jd.middleware.rpc.protocol.InvocationContext;
import com.jd.middleware.rpc.protocol.SerializeType;
import com.jd.middleware.rpc.registry.InstanceInfo;
import com.jd.middleware.rpc.registry.RegisterOptions;
import com.jd.middleware.rpc.registry.StaticRegistry;
import com.jd.middleware.rpc.serialize.SerializerFactory;
import com.jd.middleware.rpc.stream.StreamHandler;
import com.jd.middleware.rpc.transport.nativec.NativeResponseWriter;
import com.jd.middleware.rpc.transport.nativec.NativeTransportFactory;
import org.junit.Test;

import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicReference;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

/**
 * server-streaming 流式调用集成测试。
 */
public class RpcStreamTest {

    @Test
    public void testServerStreaming() throws Exception {
        StaticRegistry registry = new StaticRegistry();
        SerializerFactory sf = new SerializerFactory();
        DefaultContextMapper mapper = new DefaultContextMapper();
        NativeTransportFactory tf = new NativeTransportFactory();

        RpcServer server = new RpcServer(tf.createServer(18996), sf, mapper);
        server.setSendBackHook(new NativeResponseWriter());

        String serviceKey = ServiceKeyUtil.build("default", "stream.HelloStream", "1.0.0");
        // Provider：推送 3 条消息后 close
        server.exportStream(serviceKey, new StreamService<HelloService.HelloReq, HelloService.HelloResp>() {
            @Override
            public void handle(HelloService.HelloReq req, StreamSender sender) throws Exception {
                for (int i = 1; i <= 3; i++) {
                    sender.send("msg-" + i + "-to-" + req.getName());
                }
                sender.close();
            }
        });

        InstanceInfo instance = new InstanceInfo()
                .setServiceKey(serviceKey).setHost("127.0.0.1").setPort(18996)
                .setTransportType("native").setWeight(1);
        registry.register(instance, RegisterOptions.defaultInstance());
        server.start(18996);

        RpcClient client = new RpcClient(tf, sf, mapper, SerializeType.HESSIAN2);

        // 构造流式请求
        RpcRequest req = new RpcRequest();
        req.setServiceKey(serviceKey);
        req.setMethodName("handle");
        req.setParameterTypeNames(new String[]{HelloService.HelloReq.class.getName()});
        req.setArguments(new Object[]{new HelloService.HelloReq("streamer")});

        final CountDownLatch complete = new CountDownLatch(1);
        final AtomicInteger received = new AtomicInteger();
        final AtomicReference<String> error = new AtomicReference<String>();

        StreamHandler handler = new StreamHandler() {
            @Override
            public void onOpen(int streamId) {}
            @Override
            public void onData(int sequence, byte[] data) {
                received.incrementAndGet();
            }
            @Override
            public void onComplete() {
                complete.countDown();
            }
            @Override
            public void onError(Throwable cause) {
                error.set(cause.getMessage());
                complete.countDown();
            }
        };

        client.invokeStream(instance, req, InvocationContext.current(), 5000, handler);
        assertTrue("stream not complete in time", complete.await(10, TimeUnit.SECONDS));
        assertEquals(3, received.get());
        assertNull("should no error, but got: " + error.get(), error.get());

        client.close();
        server.getTransportServer().shutdownGracefully();
    }
}
