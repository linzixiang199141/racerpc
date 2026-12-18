'use strict';

const { Client, RpcError, BidiStream } = require('./client/client');
const { Server } = require('./server/server');

module.exports = { Client, Server, RpcError, BidiStream };
