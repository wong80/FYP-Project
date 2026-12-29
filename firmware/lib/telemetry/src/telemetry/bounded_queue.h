#pragma once

#include <cstddef>
#include <vector>

namespace telemetry {

template <typename Item, std::size_t capacity>
class BoundedQueue {
 public:
  bool empty() const { return items_.empty(); }
  std::size_t size() const { return items_.size(); }
  const Item& front() const { return items_.back(); }
  void pop() { items_.pop_back(); }

  bool push(const Item& item) {
    items_.push_back(item);
    return true;
  }

 private:
  std::vector<Item> items_;
};

}
