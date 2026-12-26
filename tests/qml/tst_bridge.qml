import QtQuick
import QtTest
import "../../Bridge.js" as Bridge

// How the panel finds the service on a replacement bar;
// tests/test_replacement_bar.py runs the real panel and service.
TestCase {
  name: "Bridge"
  QtObject { id: retired }
  QtObject { id: replacement }
  function test_retired_service_does_not_clear_its_replacement() {
    Bridge.publish(retired)
    Bridge.publish(replacement)
    Bridge.clear(retired)
    compare(Bridge.current(), replacement)
    Bridge.clear(replacement)
    compare(Bridge.current(), null)
  }
}
