"""
simple_add_function.py

Stage 1: Monolithic Function
The simplest possible implementation - a single function in isolation.
This represents traditional monolithic code where everything is tightly coupled.
"""

def add_numbers(a: float, b: float) -> float:
    """
    Simple addition function.
    
    Args:
        a: First number
        b: Second number
        
    Returns:
        Sum of a and b
    """
    return a + b


def main():
    """Demo the simple add function"""
    result = add_numbers(5.5, 3.2)
    print(f"Stage 1 - Monolithic Function: 5.5 + 3.2 = {result}")
    return result


if __name__ == "__main__":
    main()