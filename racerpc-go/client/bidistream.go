package client

import (
	"context"
	"errors"
	"fmt"
	"net"
	"sync"
	"sync/atomic"
	"time"

	"github.com/jd-middleware/racerpc-go/frame"
	"github.com/jd-middleware/racerpc-go/wire"
	"google.golang.org/protobuf/proto"
)

// BidiStream 双向流句柄。Send 发送业务消息，Recv 接收对端推送。
// 适用于 client-streaming（只 Send 不 Recv，或 Recv 单个 close）与 bidi-streaming。
type BidiStream struct {
	conn      net.Conn
	client    *Client
	streamID  int32
	requestID int64

	recvCh  chan proto.Message // server 推送的消息（STREAM_DATA）
	recvErr chan error         // server 端错误/结束
	done    chan struct{}      // 流彻底结束（任何一方 close 或 rst）
	once    sync.Once

	sendClosed atomic.Bool
}

// InvokeBidiStream 发起双向流。返回 BidiStream 供业务双向收发。
//   - newMsg：每个入站分片用此工厂构造空消息再 Unmarshal。
//   - timeoutMillis：0 表示不限；超时关闭流并返回 ctx.Err()。
func (c *Client) InvokeBidiStream(serviceKey, methodName string, args []proto.Message,
	newMsg NewMsgFn, timeoutMillis int64) (*BidiStream, error) {
	if c.closed.Load() {
		return nil, errors.New("client closed")
	}
	body, err := wire.BuildRequest(serviceKey, methodName, args)
	if err != nil {
		return nil, err
	}
	id := int64(atomic.AddUint64(&c.nextID, 1))
	streamID := int32(id)
	sh := &streamState{
		newMsg:  newMsg,
		done:    make(chan struct{}),
		bidi:    true,
		recvCh:  make(chan proto.Message, 16),
		recvErr: make(chan error, 1),
	}
	c.streamMu.Lock()
	c.streams[streamID] = sh
	c.streamMu.Unlock()

	req := &frame.Frame{
		FrameType:        frame.FrameStreamOpen,
		SerializeType:    frame.SerializeProtobuf,
		ConsistencyLevel: frame.ConsistencyAP,
		StreamID:         streamID,
		RequestID:        id,
		Body:             body,
	}
	c.mu.Lock()
	c.connMu.RLock()
	conn := c.conn
	c.connMu.RUnlock()
	if conn == nil {
		c.mu.Unlock()
		c.streamMu.Lock()
		delete(c.streams, streamID)
		c.streamMu.Unlock()
		return nil, fmt.Errorf("connection unavailable: reconnecting")
	}
	err = writeFrame(conn, req)
	c.mu.Unlock()
	if err != nil {
		c.streamMu.Lock()
		delete(c.streams, streamID)
		c.streamMu.Unlock()
		return nil, fmt.Errorf("write stream open: %w", err)
	}

	bs := &BidiStream{
		conn:      conn,
		client:    c,
		streamID:  streamID,
		requestID: id,
		recvCh:    sh.recvCh,
		recvErr:   sh.recvErr,
		done:      sh.done,
	}

	if timeoutMillis > 0 {
		go func() {
			timer := time.NewTimer(time.Duration(timeoutMillis) * time.Millisecond)
			defer timer.Stop()
			select {
			case <-timer.C:
				bs.finishWithError(context.DeadlineExceeded)
			case <-sh.done:
			}
		}()
	}

	// 流结束时清理 map
	go func() {
		<-sh.done
		c.streamMu.Lock()
		delete(c.streams, streamID)
		c.streamMu.Unlock()
	}()

	return bs, nil
}

// Send 发送一条业务消息（STREAM_DATA）。client-streaming/bidi 用。
func (b *BidiStream) Send(msg proto.Message) error {
	if b.sendClosed.Load() {
		return errors.New("send side already closed")
	}
	body, err := proto.Marshal(msg)
	if err != nil {
		return err
	}
	f := &frame.Frame{
		FrameType:        frame.FrameStreamData,
		SerializeType:    frame.SerializeProtobuf,
		ConsistencyLevel: frame.ConsistencyAP,
		StreamID:         b.streamID,
		RequestID:        b.requestID,
		Body:             body,
	}
	return writeFrame(b.conn, f)
}

// CloseSend 告知对端 client 侧发送完毕（STREAM_CLOSE）。
// 之后仍可 Recv 对端剩余推送。
func (b *BidiStream) CloseSend() error {
	if !b.sendClosed.CompareAndSwap(false, true) {
		return nil
	}
	f := &frame.Frame{
		FrameType:        frame.FrameStreamClose,
		SerializeType:    frame.SerializeProtobuf,
		ConsistencyLevel: frame.ConsistencyAP,
		StreamID:         b.streamID,
		RequestID:        b.requestID,
	}
	return writeFrame(b.conn, f)
}

// Recv 接收对端一条推送。流正常结束时返回 nil, io.EOF。
func (b *BidiStream) Recv() (proto.Message, error) {
	select {
	case msg := <-b.recvCh:
		return msg, nil
	case err := <-b.recvErr:
		if err == nil {
			return nil, errEOF
		}
		return nil, err
	case <-b.done:
		select {
		case err := <-b.recvErr:
			if err != nil {
				return nil, err
			}
		default:
		}
		return nil, errEOF
	}
}

// Close 主动关闭流（STREAM_RST）。幂等。
func (b *BidiStream) Close() error {
	b.finishWithError(errors.New("client closed stream"))
	f := &frame.Frame{
		FrameType:        frame.FrameStreamRst,
		SerializeType:    frame.SerializeProtobuf,
		ConsistencyLevel: frame.ConsistencyAP,
		StreamID:         b.streamID,
		RequestID:        b.requestID,
	}
	_ = writeFrame(b.conn, f)
	return nil
}

func (b *BidiStream) finishWithError(err error) {
	b.client.streamMu.RLock()
	sh, ok := b.client.streams[b.streamID]
	b.client.streamMu.RUnlock()
	if !ok {
		return
	}
	sh.once.Do(func() {
		select {
		case sh.recvErr <- err:
		default:
		}
		close(sh.done)
	})
}

var errEOF = errors.New("stream EOF")
