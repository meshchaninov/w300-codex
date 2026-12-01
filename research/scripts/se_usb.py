"""Minimal libusb transport for the explicitly observed USB Flash Device.

No reset, kernel-driver detach, or vendor control requests. Configuration is
selected only if the device is currently unconfigured. All IN transfers use a
large buffer and retain surplus bytes: USB packets are not serial read sizes.
"""
import ctypes as C
import json
import time


class DeviceDescriptor(C.Structure):
    _fields_ = [("bLength", C.c_uint8), ("bDescriptorType", C.c_uint8),
                ("bcdUSB", C.c_uint16), ("bDeviceClass", C.c_uint8),
                ("bDeviceSubClass", C.c_uint8), ("bDeviceProtocol", C.c_uint8),
                ("bMaxPacketSize0", C.c_uint8), ("idVendor", C.c_uint16),
                ("idProduct", C.c_uint16), ("bcdDevice", C.c_uint16),
                ("iManufacturer", C.c_uint8), ("iProduct", C.c_uint8),
                ("iSerialNumber", C.c_uint8), ("bNumConfigurations", C.c_uint8)]


class Endpoint(C.Structure):
    _fields_ = [("bLength", C.c_uint8), ("bDescriptorType", C.c_uint8),
                ("bEndpointAddress", C.c_uint8), ("bmAttributes", C.c_uint8),
                ("wMaxPacketSize", C.c_uint16), ("bInterval", C.c_uint8),
                ("bRefresh", C.c_uint8), ("bSynchAddress", C.c_uint8),
                ("extra", C.c_void_p), ("extra_length", C.c_int)]


class AltSetting(C.Structure):
    _fields_ = [(n, C.c_uint8) for n in ("bLength", "bDescriptorType", "bInterfaceNumber",
                "bAlternateSetting", "bNumEndpoints", "bInterfaceClass", "bInterfaceSubClass",
                "bInterfaceProtocol", "iInterface")] + [
                ("endpoint", C.POINTER(Endpoint)), ("extra", C.c_void_p), ("extra_length", C.c_int)]


class Interface(C.Structure):
    _fields_ = [("altsetting", C.POINTER(AltSetting)), ("num_altsetting", C.c_int)]


class Configuration(C.Structure):
    _fields_ = [("bLength", C.c_uint8), ("bDescriptorType", C.c_uint8),
                ("wTotalLength", C.c_uint16)] + [(n, C.c_uint8) for n in (
                "bNumInterfaces", "bConfigurationValue", "iConfiguration", "bmAttributes", "MaxPower")] + [
                ("interface", C.POINTER(Interface)), ("extra", C.c_void_p), ("extra_length", C.c_int)]


def load_library():
    lib = C.CDLL("/opt/homebrew/opt/libusb/lib/libusb-1.0.dylib")
    signatures = {
        "libusb_init": ([C.POINTER(C.c_void_p)], C.c_int),
        "libusb_exit": ([C.c_void_p], None),
        "libusb_get_device_list": ([C.c_void_p, C.POINTER(C.POINTER(C.c_void_p))], C.c_ssize_t),
        "libusb_free_device_list": ([C.POINTER(C.c_void_p), C.c_int], None),
        "libusb_get_device_descriptor": ([C.c_void_p, C.POINTER(DeviceDescriptor)], C.c_int),
        "libusb_get_config_descriptor": ([C.c_void_p, C.c_uint8, C.POINTER(C.POINTER(Configuration))], C.c_int),
        "libusb_free_config_descriptor": ([C.POINTER(Configuration)], None),
        "libusb_open": ([C.c_void_p, C.POINTER(C.c_void_p)], C.c_int),
        "libusb_close": ([C.c_void_p], None),
        "libusb_get_configuration": ([C.c_void_p, C.POINTER(C.c_int)], C.c_int),
        "libusb_set_configuration": ([C.c_void_p, C.c_int], C.c_int),
        "libusb_claim_interface": ([C.c_void_p, C.c_int], C.c_int),
        "libusb_release_interface": ([C.c_void_p, C.c_int], C.c_int),
        "libusb_bulk_transfer": ([C.c_void_p, C.c_uint8, C.c_void_p, C.c_int,
                                  C.POINTER(C.c_int), C.c_uint], C.c_int),
        "libusb_error_name": ([C.c_int], C.c_char_p),
    }
    for name, (args, result) in signatures.items():
        fn = getattr(lib, name)
        fn.argtypes = args
        fn.restype = result
    return lib


class USBLink:
    def __init__(self, vendor, product, lib=None, ctx=None, verbose=True):
        started = time.monotonic()
        self.lib = lib or load_library()
        self.ctx = ctx or C.c_void_p()
        self.handle = C.c_void_p()
        self.claimed = False
        self.buffer = bytearray()
        self.metadata = {"vendor_id": hex(vendor), "product_id": hex(product)}
        if ctx is None:
            self.check(self.lib.libusb_init(C.byref(self.ctx)), "init")
        devices = C.POINTER(C.c_void_p)()
        config = C.POINTER(Configuration)()
        try:
            count = self.lib.libusb_get_device_list(self.ctx, C.byref(devices))
            self.check(count, "device list")
            matching = []
            for i in range(count):
                desc = DeviceDescriptor()
                self.check(self.lib.libusb_get_device_descriptor(devices[i], C.byref(desc)), "descriptor")
                if (desc.idVendor, desc.idProduct) == (vendor, product):
                    matching.append(devices[i])
            if len(matching) != 1:
                raise RuntimeError("Expected exactly one matching flash device")
            dev = matching[0]
            self.check(self.lib.libusb_get_config_descriptor(dev, 0, C.byref(config)), "configuration descriptor")
            cfg = config.contents
            self.metadata["configuration"] = cfg.bConfigurationValue
            self.metadata["interfaces"] = []
            choices = []
            for i in range(cfg.bNumInterfaces):
                interface = cfg.interface[i]
                for j in range(interface.num_altsetting):
                    alt = interface.altsetting[j]
                    endpoints = [{"address": ep.bEndpointAddress, "attributes": ep.bmAttributes,
                                  "max_packet": ep.wMaxPacketSize} for ep in alt.endpoint[:alt.bNumEndpoints]]
                    self.metadata["interfaces"].append({"number": alt.bInterfaceNumber,
                        "alternate": alt.bAlternateSetting, "class": alt.bInterfaceClass,
                        "subclass": alt.bInterfaceSubClass, "protocol": alt.bInterfaceProtocol,
                        "endpoints": endpoints})
                    ins = [ep for ep in endpoints if ep["attributes"] & 3 == 2 and ep["address"] & 0x80]
                    outs = [ep for ep in endpoints if ep["attributes"] & 3 == 2 and not ep["address"] & 0x80]
                    if alt.bAlternateSetting == 0 and len(ins) == len(outs) == 1:
                        choices.append((alt.bInterfaceNumber, ins[0]["address"], outs[0]["address"]))
            if verbose:
                print(json.dumps({"usb_descriptors": self.metadata}), flush=True)
            if len(choices) != 1:
                raise RuntimeError("Ambiguous USB endpoints; refusing to guess")
            self.interface, self.ep_in, self.ep_out = choices[0]
            self.check(self.lib.libusb_open(dev, C.byref(self.handle)), "open")
            if verbose:
                print(json.dumps({"usb_open_elapsed_ms": round((time.monotonic()-started)*1000)}), flush=True)
            current = C.c_int()
            self.check(self.lib.libusb_get_configuration(self.handle, C.byref(current)), "get configuration")
            if verbose:
                print(json.dumps({"active_configuration": current.value, "elapsed_ms": round((time.monotonic()-started)*1000)}), flush=True)
            if current.value == 0:
                self.check(self.lib.libusb_set_configuration(self.handle, cfg.bConfigurationValue), "configure")
            elif current.value != cfg.bConfigurationValue:
                raise RuntimeError("Unexpected active configuration")
            self.check(self.lib.libusb_claim_interface(self.handle, self.interface), "claim interface")
            self.claimed = True
        except BaseException:
            if config:
                self.lib.libusb_free_config_descriptor(config)
                config = C.POINTER(Configuration)()
            if devices:
                self.lib.libusb_free_device_list(devices, 1)
                devices = C.POINTER(C.c_void_p)()
            self.close(exit_context=ctx is None)
            raise
        finally:
            if config:
                self.lib.libusb_free_config_descriptor(config)
            if devices:
                self.lib.libusb_free_device_list(devices, 1)

    def check(self, value, operation):
        if value < 0:
            raise RuntimeError(operation + ": " + self.lib.libusb_error_name(value).decode())
        return value

    def close(self, exit_context=True):
        if self.handle:
            if self.claimed:
                self.lib.libusb_release_interface(self.handle, self.interface)
            self.lib.libusb_close(self.handle)
            self.handle = C.c_void_p()
        if self.ctx and exit_context:
            self.lib.libusb_exit(self.ctx)
            self.ctx = C.c_void_p()

    def write(self, data, timeout=5000):
        # Finite timeout and full-write check: never silently truncate loader data.
        buf = C.create_string_buffer(data)
        done = C.c_int()
        rc = self.lib.libusb_bulk_transfer(self.handle, self.ep_out, buf, len(data), C.byref(done), timeout)
        self.check(rc, "bulk write")
        if done.value != len(data):
            raise RuntimeError("Short USB write")

    def read_usb(self, timeout=1000):
        buf = C.create_string_buffer(65536)
        done = C.c_int()
        rc = self.lib.libusb_bulk_transfer(self.handle, self.ep_in, buf, len(buf), C.byref(done), timeout)
        if rc != -7:  # LIBUSB_ERROR_TIMEOUT can still return partial data.
            self.check(rc, "bulk read")
        return bytes(buf.raw[:done.value])

    def read(self, size, timeout=5):
        deadline = time.monotonic() + timeout
        while len(self.buffer) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("USB read timed out: need %d, buffered %d" % (size, len(self.buffer)))
            self.buffer.extend(self.read_usb(max(1, min(1000, int(remaining * 1000)))))
        result = bytes(self.buffer[:size])
        del self.buffer[:size]
        return result

    def read_idle(self, timeout=2):
        result = bytes(self.buffer)
        self.buffer.clear()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            chunk = self.read_usb(150 if result else 500)
            result += chunk
            if result and not chunk:
                return result
            if len(result) > 4096:
                raise RuntimeError("Unexpectedly long boot response")
        return result


def wait_flash(seconds, after_disconnect=False):
    print("Waiting for USB Flash Device; connect powered-off W300 with C held.", flush=True)
    deadline = time.monotonic() + seconds
    # Start IOKit/libusb discovery before connection, not inside the short boot window.
    lib = load_library()
    ctx = C.c_void_p()
    rc = lib.libusb_init(C.byref(ctx))
    if rc < 0:
        raise RuntimeError(lib.libusb_error_name(rc).decode())
    transferred = False
    attempts = 0
    try:
        while time.monotonic() < deadline:
            devices = C.POINTER(C.c_void_p)()
            count = lib.libusb_get_device_list(ctx, C.byref(devices))
            if count < 0:
                raise RuntimeError(lib.libusb_error_name(count).decode())
            matches = 0
            try:
                for i in range(count):
                    desc = DeviceDescriptor()
                    if lib.libusb_get_device_descriptor(devices[i], C.byref(desc)) == 0:
                        matches += (desc.idVendor, desc.idProduct) == (0x0bdb, 0x100e)
            finally:
                lib.libusb_free_device_list(devices, 1)
            if matches > 1:
                raise RuntimeError("Multiple flash devices")
            if after_disconnect:
                if not matches:
                    after_disconnect = False
                    print("USB disconnected; waiting for fresh boot connection.", flush=True)
                time.sleep(0.01)
                continue
            if matches:
                try:
                    result = USBLink(0x0bdb, 0x100e, lib=lib, ctx=ctx, verbose=attempts == 0)
                except RuntimeError as exc:
                    # On Darwin, a browser's temporary exclusive open is mapped by
                    # libusb to NO_DEVICE at SetConfiguration (kIOReturnNotOpen).
                    # Reopen, never reset or seize another application's interface.
                    if not any(e in str(exc) for e in ("LIBUSB_ERROR_NO_DEVICE", "LIBUSB_ERROR_ACCESS", "LIBUSB_ERROR_BUSY")):
                        raise
                    attempts += 1
                    if attempts % 20 == 1:
                        print(json.dumps({"waiting_for_usb_access": str(exc), "attempt": attempts}), flush=True)
                    time.sleep(0.1)
                    continue
                transferred = True
                print(json.dumps({"usb_claimed": True, "attempt": attempts+1}), flush=True)
                return result
            time.sleep(0.01)
        raise TimeoutError("No flash device detected")
    finally:
        if not transferred:
            lib.libusb_exit(ctx)

