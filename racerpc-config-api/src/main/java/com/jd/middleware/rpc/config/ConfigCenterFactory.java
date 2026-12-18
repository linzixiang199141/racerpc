package com.jd.middleware.rpc.config;

/**
 * ConfigCenter SPI 工厂。
 */
public interface ConfigCenterFactory {

    ConfigCenter create(ConfigCenterConfig config);

    String type();   // nacos | apollo | etcd | custom
}
