// SPDX-License-Identifier: BSD-2-Clause-Patent
// The caller supplies the first window's existing unbound media descriptor.
#pragma once

_Static_assert(sizeof(struct ifreq) == 32 && sizeof(struct ifdevmtu) == 12 &&
               offsetof(struct ifreq, ifr_devmtu) == 16, "unexpected Darwin ifdevmtu layout");

struct AppMtu {
    const char *status;
    int error, get, current, minimum, maximum;
    bool haveGet, haveDevice;
};

static struct AppMtu read_mtu(int fd)
{
    struct ifreq plain = {.ifr_name = "en0"};
    if (ioctl(fd, SIOCGIFMTU, &plain) < 0)
        return (struct AppMtu){.status = "query_error", .error = errno};
    struct AppMtu result = {.haveGet = true, .get = plain.ifr_mtu};
    // Use a fresh, zeroed union. An unwritten device value cannot inherit
    // a successful plain GET or resemble this board's fixed 1500-byte MTU.
    struct ifreq device = {.ifr_name = "en0"};
    if (ioctl(fd, SIOCGIFDEVMTU, &device) < 0) {
        result.error = errno;
        result.status = "device_error";
        return result;
    }
    result.haveDevice = true;
    result.current = device.ifr_devmtu.ifdm_current;
    result.minimum = device.ifr_devmtu.ifdm_min;
    result.maximum = device.ifr_devmtu.ifdm_max;
    result.status = (result.get == 1500 && result.current == 1500 &&
                     result.minimum == 1500 && result.maximum == 1500) ? "ok" : "mismatch";
    return result;
}

static bool append_mtu(char *buffer, size_t size, const struct AppMtu *m)
{
    const size_t used = strlen(buffer);
    if (used >= size) return false;
    char get[16] = "null", current[16] = "null", minimum[16] = "null", maximum[16] = "null";
    if (m->haveGet) snprintf(get, sizeof get, "%d", m->get);
    if (m->haveDevice) {
        snprintf(current, sizeof current, "%d", m->current);
        snprintf(minimum, sizeof minimum, "%d", m->minimum);
        snprintf(maximum, sizeof maximum, "%d", m->maximum);
    }
    const int n = snprintf(buffer + used, size - used,
        ",\"mtu\":{\"status\":\"%s\",\"errno\":%d,\"get\":%s,\"current\":%s,\"min\":%s,\"max\":%s}",
        m->status, m->error, get, current, minimum, maximum);
    return n > 0 && (size_t)n < size - used;
}
