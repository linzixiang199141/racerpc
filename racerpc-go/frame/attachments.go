package frame

import (
	"encoding/binary"
)

// EncodeAttachments 编码 attachments 为紧凑 kv 字节，与 Java DefaultAttachmentsCodec 逐字节一致。
// 格式：[entryCount(2B)] [keyLen(2B) key][valLen(4B) val] ...
func EncodeAttachments(m map[string]string) []byte {
	if len(m) == 0 {
		return []byte{}
	}
	out := make([]byte, 2)
	binary.BigEndian.PutUint16(out[0:2], uint16(len(m)))
	for k, v := range m {
		kb := []byte(k)
		vb := []byte(v)
		klen := make([]byte, 2)
		binary.BigEndian.PutUint16(klen, uint16(len(kb)))
		out = append(out, klen...)
		out = append(out, kb...)
		vlen := make([]byte, 4)
		binary.BigEndian.PutUint32(vlen, uint32(len(vb)))
		out = append(out, vlen...)
		out = append(out, vb...)
	}
	return out
}

// DecodeAttachments 反编码 attachments。
func DecodeAttachments(b []byte) map[string]string {
	m := map[string]string{}
	if len(b) == 0 {
		return m
	}
	if len(b) < 2 {
		return m
	}
	count := int(binary.BigEndian.Uint16(b[0:2]))
	off := 2
	for i := 0; i < count; i++ {
		if off+2 > len(b) {
			break
		}
		klen := int(binary.BigEndian.Uint16(b[off : off+2]))
		off += 2
		if off+klen > len(b) {
			break
		}
		k := string(b[off : off+klen])
		off += klen
		if off+4 > len(b) {
			break
		}
		vlen := int(binary.BigEndian.Uint32(b[off : off+4]))
		off += 4
		if off+vlen > len(b) {
			break
		}
		v := string(b[off : off+vlen])
		off += vlen
		m[k] = v
	}
	return m
}
