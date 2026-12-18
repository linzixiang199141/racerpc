package com.jd.middleware.rpc.example;

import com.jd.middleware.rpc.transport.nativec.NativeTransportFactory;
import com.jd.middleware.rpc.core.UnaryInterceptor;
import com.jd.middleware.rpc.core.DefaultContextMapper;
import com.jd.middleware.rpc.observation.PrometheusMetricsProvider;
import io.prometheus.client.CollectorRegistry;
import java.util.Collections;
import com.jd.middleware.rpc.RpcErrorCode;
import com.jd.middleware.rpc.RpcException;
import com.jd.middleware.rpc.cluster.FailoverClusterInvoker;
import com.jd.middleware.rpc.cluster.InvocationOptions;
import com.jd.middleware.rpc.cluster.RandomLoadBalance;
import com.jd.middleware.rpc.core.ReferFactory;
import com.jd.middleware.rpc.core.RegistryDiscovery;
import com.jd.middleware.rpc.core.RpcClient;
import com.jd.middleware.rpc.core.RpcIdempotent;
import com.jd.middleware.rpc.core.RpcRequest;
import com.jd.middleware.rpc.protocol.InvocationContext;
import com.jd.middleware.rpc.protocol.SerializeType;
import com.jd.middleware.rpc.registry.InstanceInfo;
import com.jd.middleware.rpc.registry.RegisterOptions;
import com.jd.middleware.rpc.registry.StaticRegistry;
import org.junit.Test;

import java.util.concurrent.CompletableFuture;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.fail;
import static org.junit.Assert.assertThrows;

public class FailoverPolicyTest {
    public interface Operations {
        String create();
        @RpcIdempotent String read();
    }

    @Test
    public void retryRequiresAnIdempotentMethodAndATransientFailure() {
        assertAttempts(false, RpcErrorCode.TIMEOUT, 1);
        assertAttempts(true, RpcErrorCode.BAD_REQUEST, 1);
        assertAttempts(true, RpcErrorCode.LIMIT, 1);
        assertAttempts(true, RpcErrorCode.NETWORK, 2);
        assertAttempts(true, RpcErrorCode.TIMEOUT, 2);
    }

    @Test
    public void aRetryCountsTwoAttemptsAndOneLogicalCall() {
        String key = "test/Operations:1";
        RpcClient client = new RpcClient(new NativeTransportFactory(), null,
                new DefaultContextMapper(), SerializeType.PROTOBUF);
        CollectorRegistry samples = new CollectorRegistry();
        client.setMetricsProvider(new PrometheusMetricsProvider(samples));
        AtomicInteger attempts = new AtomicInteger();
        AtomicInteger callCompletions = new AtomicInteger();
        client.setInterceptors(Collections.singletonList((stage, service, method, protocol, metadata, args) -> {
            if (stage == UnaryInterceptor.Stage.CLIENT_ATTEMPT) {
                RpcErrorCode code = attempts.incrementAndGet() == 1 ? RpcErrorCode.NETWORK : RpcErrorCode.LIMIT;
                throw new RpcException(code, "attempt rejected");
            }
            return (value, error, duration) -> callCompletions.incrementAndGet();
        }));
        StaticRegistry registry = new StaticRegistry();
        RandomLoadBalance balance = new RandomLoadBalance();
        Operations proxy = new ReferFactory(new RegistryDiscovery(registry), client).create(
                Operations.class, key, InvocationOptions.defaults().setRetries(2), balance, new FailoverClusterInvoker(balance));
        try {
            assertEquals(RpcErrorCode.NO_PROVIDER,
                    assertThrows(RpcException.class, proxy::read).getCode());
            registry.register(new InstanceInfo().setServiceKey(key).setHost("localhost").setPort(1000),
                    RegisterOptions.defaultInstance());
            assertEquals(RpcErrorCode.LIMIT,
                    assertThrows(RpcException.class, proxy::read).getCode());
            String[] labels = {"service","method","outcome"};
            assertEquals(1.0, samples.getSampleValue("rpc_client_logical_calls_total", labels, new String[]{key,"read","LIMIT"}), 0);
            assertEquals(1.0, samples.getSampleValue("rpc_client_logical_calls_total", labels, new String[]{key,"read","NO_PROVIDER"}), 0);
            for (String outcome : new String[]{"NETWORK", "LIMIT"}) {
                assertEquals(1.0, samples.getSampleValue("rpc_client_attempts_total", labels, new String[]{key,"read",outcome}), 0);
            }
            assertEquals(2, attempts.get());
            assertEquals(2, callCompletions.get());
        } finally {
            client.close();
        }
    }

    private void assertAttempts(boolean read, RpcErrorCode error, int expectedCalls) {
        AtomicInteger calls = new AtomicInteger();
        RpcClient client = new RpcClient(null, null, null, SerializeType.PROTOBUF) {
            @Override public String transportType() { return "native"; }
            @Override
            public CompletableFuture<Object> invoke(InstanceInfo instance, RpcRequest req,
                                                     InvocationContext ctx, long timeout) {
                if (calls.incrementAndGet() == 1) {
                    CompletableFuture<Object> failed = new CompletableFuture<>();
                    failed.completeExceptionally(new RpcException(error, "first attempt"));
                    return failed;
                }
                return CompletableFuture.completedFuture("ok");
            }
        };
        StaticRegistry registry = new StaticRegistry();
        String key = "test/Operations:1";
        registry.register(new InstanceInfo().setServiceKey(key).setHost("localhost").setPort(1000),
                RegisterOptions.defaultInstance());
        RandomLoadBalance balance = new RandomLoadBalance();
        Operations proxy = new ReferFactory(new RegistryDiscovery(registry), client).create(
                Operations.class, key, InvocationOptions.defaults().setRetries(2), balance,
                new FailoverClusterInvoker(balance));
        try {
            String result = read ? proxy.read() : proxy.create();
            if (expectedCalls == 1) fail("unexpected retry");
            assertEquals("ok", result);
        } catch (RpcException e) {
            assertEquals(error, e.getCode());
        } finally {
            client.close();
        }
        assertEquals(expectedCalls, calls.get());
    }
}
