#pragma once

#include <array>
#include <cstddef>

namespace telemetry {

template <typename Item, std::size_t capacity>
class BoundedQueue {
 public:
  bool empty() const { return size_ == 0; }
  std::size_t size() const { return size_; }
  const Item& front() const { return items_[first_]; }

  void pop() {
    first_ = (first_ + 1) % capacity;
    --size_;
  }

  bool push(const Item& item) {
    const bool hasRoom = size_ < capacity;
    if (!hasRoom) pop();
    items_[(first_ + size_) % capacity] = item;
    ++size_;
    return hasRoom;
  }

 private:
  std::array<Item, capacity> items_{};
  std::size_t first_ = 0;
  std::size_t size_ = 0;
};

}
