namespace go demo
namespace py demo

service EchoService {
    string echo(1: required string message)
}
