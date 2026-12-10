"""
Multiple Header Detection Algorithms for Excel sheets.

This module provides various strategies to detect header rows:
1. Data Type Heuristic - Analyzes data types (strings vs numbers)
2. Entropy-Based - Measures information entropy in rows
3. Uniqueness-Based - Checks for unique values in rows
4. Statistical Consistency - Analyzes similarity of consecutive rows
5. Gap Detection - Looks for structural breaks in data
6. Machine Learning (Rule-Based) - Uses multiple weighted features
7. Column Name Pattern - Detects common header patterns
8. Format-Based - Uses cell formatting and styling
9. Whitespace & Case Analysis - Analyzes text characteristics
10. Content Density - Measures data distribution
"""

import openpyxl
import pandas as pd
from datetime import datetime
from collections import Counter
import numpy as np
from math import log2


class HeaderDetectionAlgorithms:
    """Collection of different header detection algorithms."""
    
    def __init__(self, ws, max_rows_to_check=25):
        """
        Initialize with a worksheet.
        
        Args:
            ws: openpyxl worksheet object
            max_rows_to_check: Maximum rows to scan for header
        """
        self.ws = ws
        self.max_rows_to_check = max_rows_to_check
        self.max_cols = ws.max_column
        
    def get_row_values(self, row_num):
        """Extract values from a row."""
        return [cell.value for cell in self.ws[row_num]]
    
    def get_non_empty_values(self, row_num):
        """Get non-None values from a row."""
        return [v for v in self.get_row_values(row_num) if v is not None]
    
    # ==================== ALGORITHM 1: DATA TYPE HEURISTIC ====================
    def algorithm_1_data_type_heuristic(self):
        """
        Strategy: Headers are predominantly text; data rows mix text, numbers, and dates.
        
        Returns:
            Tuple: (header_row_number, confidence_score)
        """
        best_row = None
        best_score = 0
        
        for row_num in range(1, min(self.max_rows_to_check + 1, self.ws.max_row + 1)):
            non_empty = self.get_non_empty_values(row_num)
            
            if len(non_empty) < 3:
                continue
            
            # Count types
            string_count = sum(1 for v in non_empty if isinstance(v, str))
            numeric_count = sum(1 for v in non_empty if isinstance(v, (int, float)))
            date_count = sum(1 for v in non_empty if isinstance(v, datetime))
            
            total = len(non_empty)
            
            # Header characteristics
            string_ratio = string_count / total
            date_ratio = date_count / total
            
            # Score: high if mostly strings, no dates, varied lengths
            if date_ratio == 0:  # Headers shouldn't have dates
                score = string_ratio * 100
                score += (1 - numeric_count / total) * 50  # Fewer numbers is better
                
                if score > best_score:
                    best_score = score
                    best_row = row_num
        
        return best_row, best_score / 100
    
    # ==================== ALGORITHM 2: ENTROPY-BASED ====================
    def algorithm_2_entropy_based(self):
        """
        Strategy: Headers have higher entropy (more unique values and patterns).
        Entropy measures randomness/information content.
        
        Returns:
            Tuple: (header_row_number, entropy_score)
        """
        def calculate_entropy(values):
            """Calculate Shannon entropy of values."""
            if not values:
                return 0
            
            # Convert to strings for analysis
            str_values = [str(v).lower() for v in values]
            counter = Counter(str_values)
            
            total = len(str_values)
            entropy = 0
            
            for count in counter.values():
                prob = count / total
                if prob > 0:
                    entropy -= prob * log2(prob)
            
            return entropy
        
        best_row = None
        best_entropy = 0
        
        for row_num in range(1, min(self.max_rows_to_check + 1, self.ws.max_row + 1)):
            non_empty = self.get_non_empty_values(row_num)
            
            if len(non_empty) < 3:
                continue
            
            entropy = calculate_entropy(non_empty)
            
            if entropy > best_entropy:
                best_entropy = entropy
                best_row = row_num
        
        return best_row, best_entropy
    
    # ==================== ALGORITHM 3: UNIQUENESS-BASED ====================
    def algorithm_3_uniqueness_based(self):
        """
        Strategy: Headers have mostly unique values; data rows have repeated patterns.
        
        Returns:
            Tuple: (header_row_number, uniqueness_score)
        """
        best_row = None
        best_score = 0
        
        for row_num in range(1, min(self.max_rows_to_check + 1, self.ws.max_row + 1)):
            non_empty = self.get_non_empty_values(row_num)
            
            if len(non_empty) < 3:
                continue
            
            # Count unique values
            unique_count = len(set(str(v).lower() for v in non_empty))
            total_count = len(non_empty)
            uniqueness_ratio = unique_count / total_count
            
            # Headers should have mostly unique values
            if uniqueness_ratio > best_score:
                best_score = uniqueness_ratio
                best_row = row_num
        
        return best_row, best_score
    
    # ==================== ALGORITHM 4: STATISTICAL CONSISTENCY ====================
    def algorithm_4_statistical_consistency(self):
        """
        Strategy: Headers differ significantly from the first data row.
        The next row after header is usually quite different (different data types).
        
        Returns:
            Tuple: (header_row_number, dissimilarity_score)
        """
        best_row = None
        best_score = 0
        
        for row_num in range(1, min(self.max_rows_to_check + 1, self.ws.max_row)):
            current_row = self.get_non_empty_values(row_num)
            next_row = self.get_non_empty_values(row_num + 1)
            
            if len(current_row) < 3 or len(next_row) < 3:
                continue
            
            # Analyze type differences
            current_types = [type(v).__name__ for v in current_row]
            next_types = [type(v).__name__ for v in next_row]
            
            # If current is mostly 'str' and next is mostly 'int'/'float'/'datetime',
            # current is likely header
            current_str_count = current_types.count('str')
            next_str_count = next_types.count('str')
            next_numeric_count = next_types.count('int') + next_types.count('float')
            
            # Score based on type contrast
            score = 0
            if current_str_count > len(current_row) * 0.6:  # Current is mostly strings
                if next_numeric_count > len(next_row) * 0.3:  # Next has numbers
                    score = (current_str_count / len(current_row)) + \
                            (next_numeric_count / len(next_row))
            
            if score > best_score:
                best_score = score
                best_row = row_num
        
        return best_row, best_score
    
    # ==================== ALGORITHM 5: GAP DETECTION ====================
    def algorithm_5_gap_detection(self):
        """
        Strategy: Headers often have a blank row before them or represent a structural break.
        Looks for rows where non-empty cell count suddenly increases.
        
        Returns:
            Tuple: (header_row_number, gap_score)
        """
        # Calculate non-empty cell count per row
        row_densities = []
        
        for row_num in range(1, min(self.max_rows_to_check + 1, self.ws.max_row + 1)):
            non_empty_count = len(self.get_non_empty_values(row_num))
            row_densities.append((row_num, non_empty_count))
        
        best_row = None
        best_gap = 0
        
        # Look for the biggest jump in data density
        for i in range(1, len(row_densities)):
            prev_density = row_densities[i - 1][1]
            curr_density = row_densities[i][1]
            
            if prev_density > 0 and curr_density > 0:
                gap = abs(curr_density - prev_density) / max(prev_density, curr_density)
                
                # Headers often come after sparse rows
                if gap > best_gap and prev_density < 3:
                    best_gap = gap
                    best_row = row_densities[i][0]
        
        return best_row, best_gap if best_row else 0
    
    # ==================== ALGORITHM 6: WEIGHTED ML APPROACH ====================
    def algorithm_6_ml_weighted_features(self):
        """
        Strategy: Combines multiple weighted features for robust detection.
        Uses a scoring system with multiple criteria.
        
        Returns:
            Tuple: (header_row_number, combined_score)
        """
        best_row = None
        best_score = 0
        
        for row_num in range(1, min(self.max_rows_to_check + 1, self.ws.max_row + 1)):
            values = self.get_non_empty_values(row_num)
            
            if len(values) < 3:
                continue
            
            score = 0
            weights = {
                'string_ratio': 0.30,
                'uniqueness': 0.25,
                'no_dates': 0.20,
                'length_consistency': 0.15,
                'no_numbers': 0.10
            }
            
            # Feature 1: String ratio (should be high)
            string_count = sum(1 for v in values if isinstance(v, str))
            string_ratio = string_count / len(values)
            score += string_ratio * weights['string_ratio']
            
            # Feature 2: Uniqueness (should be high)
            unique_count = len(set(str(v).lower() for v in values))
            uniqueness = unique_count / len(values)
            score += uniqueness * weights['uniqueness']
            
            # Feature 3: No dates (headers shouldn't have dates)
            date_count = sum(1 for v in values if isinstance(v, datetime))
            no_dates = 1.0 if date_count == 0 else 0.0
            score += no_dates * weights['no_dates']
            
            # Feature 4: Consistent text length (headers are descriptive)
            str_values = [v for v in values if isinstance(v, str)]
            if str_values:
                lengths = [len(str(v)) for v in str_values]
                avg_length = np.mean(lengths)
                length_consistency = 1.0 if avg_length > 3 else 0.5
                score += length_consistency * weights['length_consistency']
            
            # Feature 5: Few numbers (headers shouldn't have many numbers)
            numeric_count = sum(1 for v in values if isinstance(v, (int, float)))
            no_numbers = 1.0 - (numeric_count / len(values))
            score += no_numbers * weights['no_numbers']
            
            if score > best_score:
                best_score = score
                best_row = row_num
        
        return best_row, best_score
    
    # ==================== ALGORITHM 7: COLUMN NAME PATTERN ====================
    def algorithm_7_column_name_pattern(self):
        """
        Strategy: Detects common header patterns like capitalization, colons, spaces.
        Headers typically use descriptive naming conventions.
        
        Returns:
            Tuple: (header_row_number, pattern_score)
        """
        best_row = None
        best_score = 0
        
        for row_num in range(1, min(self.max_rows_to_check + 1, self.ws.max_row + 1)):
            values = self.get_non_empty_values(row_num)
            
            if len(values) < 3:
                continue
            
            str_values = [str(v) for v in values if isinstance(v, str)]
            
            if not str_values:
                continue
            
            score = 0
            
            # Check for header patterns
            for val in str_values:
                # Capitalized words (Title Case or ALL CAPS)
                if val and (val[0].isupper() or val.isupper()):
                    score += 0.3
                
                # Contains spaces or special chars (descriptive)
                if ' ' in val or ':' in val or '(' in val:
                    score += 0.3
                
                # Reasonable length (not too short, not too long)
                if 3 <= len(val) <= 100:
                    score += 0.2
                
                # Contains common header keywords
                keywords = ['price', 'date', 'rate', 'value', 'id', 'name', 'code', 'diff', 'pump']
                if any(kw in val.lower() for kw in keywords):
                    score += 0.2
            
            avg_score = score / len(str_values) if str_values else 0
            
            if avg_score > best_score:
                best_score = avg_score
                best_row = row_num
        
        return best_row, best_score
    
    # ==================== ALGORITHM 8: FORMAT-BASED ====================
    def algorithm_8_format_based(self):
        """
        Strategy: Checks Excel cell formatting (bold, background color, etc).
        Headers are often formatted differently than data.
        
        Returns:
            Tuple: (header_row_number, format_score)
        """
        best_row = None
        best_score = 0
        
        for row_num in range(1, min(self.max_rows_to_check + 1, self.ws.max_row + 1)):
            row_cells = list(self.ws[row_num])
            non_empty_cells = [c for c in row_cells if c.value is not None]
            
            if len(non_empty_cells) < 3:
                continue
            
            score = 0
            formatted_count = 0
            
            for cell in non_empty_cells:
                # Check for bold formatting
                if cell.font and cell.font.bold:
                    score += 0.5
                    formatted_count += 1
                
                # Check for background color/fill
                if cell.fill and cell.fill.start_color and \
                   cell.fill.start_color.index not in ('00000000', 0, None):
                    score += 0.3
                    formatted_count += 1
                
                # Check for borders
                if cell.border and (cell.border.top or cell.border.bottom):
                    score += 0.2
                    formatted_count += 1
            
            # Higher score if most cells are formatted
            if formatted_count > len(non_empty_cells) * 0.5:
                score = score / len(non_empty_cells)
                
                if score > best_score:
                    best_score = score
                    best_row = row_num
        
        return best_row, best_score
    
    # ==================== ALGORITHM 9: WHITESPACE & CASE ANALYSIS ====================
    def algorithm_9_whitespace_case_analysis(self):
        """
        Strategy: Headers typically use consistent case and whitespace patterns.
        
        Returns:
            Tuple: (header_row_number, consistency_score)
        """
        best_row = None
        best_score = 0
        
        for row_num in range(1, min(self.max_rows_to_check + 1, self.ws.max_row + 1)):
            values = self.get_non_empty_values(row_num)
            
            if len(values) < 3:
                continue
            
            str_values = [str(v) for v in values if isinstance(v, str)]
            
            if not str_values:
                continue
            
            # Analyze case and whitespace consistency
            title_case_count = sum(1 for v in str_values if v and v[0].isupper() and ' ' in v)
            all_upper_count = sum(1 for v in str_values if v.isupper())
            mixed_case_count = sum(1 for v in str_values if any(c.isupper() for c in v))
            spaces_count = sum(1 for v in str_values if ' ' in v)
            
            # Headers typically have consistent case and spaces
            consistency = 0
            
            if title_case_count > len(str_values) * 0.5:
                consistency = 1.0
            elif all_upper_count == len(str_values):
                consistency = 0.8
            elif mixed_case_count > len(str_values) * 0.7:
                consistency = 0.6
            
            # Bonus if most have spaces (descriptive)
            if spaces_count > len(str_values) * 0.5:
                consistency *= 1.2
            
            if consistency > best_score:
                best_score = min(consistency, 1.0)
                best_row = row_num
        
        return best_row, best_score
    
    # ==================== ALGORITHM 10: CONTENT DENSITY ====================
    def algorithm_10_content_density(self):
        """
        Strategy: Headers have balanced content (not sparse, not all cells filled).
        Data rows often have missing values or are more sparse.
        
        Returns:
            Tuple: (header_row_number, density_score)
        """
        best_row = None
        best_score = 0
        target_density = 0.8  # Headers typically fill 80% of columns
        
        for row_num in range(1, min(self.max_rows_to_check + 1, self.ws.max_row + 1)):
            values = self.get_row_values(row_num)
            non_empty_count = len([v for v in values if v is not None])
            total_cols = len(values)
            
            if total_cols == 0:
                continue
            
            density = non_empty_count / total_cols
            
            # Score is high when density is close to target
            score = 1.0 - abs(density - target_density)
            
            if score > best_score:
                best_score = score
                best_row = row_num
        
        return best_row, best_score
    
    def run_all_algorithms(self):
        """Run all algorithms and return results."""
        results = {
            'Algorithm 1: Data Type Heuristic': self.algorithm_1_data_type_heuristic(),
            'Algorithm 2: Entropy-Based': self.algorithm_2_entropy_based(),
            'Algorithm 3: Uniqueness-Based': self.algorithm_3_uniqueness_based(),
            'Algorithm 4: Statistical Consistency': self.algorithm_4_statistical_consistency(),
            'Algorithm 5: Gap Detection': self.algorithm_5_gap_detection(),
            'Algorithm 6: ML Weighted Features': self.algorithm_6_ml_weighted_features(),
            'Algorithm 7: Column Name Pattern': self.algorithm_7_column_name_pattern(),
            'Algorithm 8: Format-Based': self.algorithm_8_format_based(),
            'Algorithm 9: Whitespace & Case': self.algorithm_9_whitespace_case_analysis(),
            'Algorithm 10: Content Density': self.algorithm_10_content_density(),
        }
        
        return results


def print_results(results):
    """Print comparison of all algorithm results."""
    print("\n" + "=" * 80)
    print("HEADER DETECTION ALGORITHM COMPARISON")
    print("=" * 80 + "\n")
    
    print(f"{'Algorithm':<40} {'Detected Row':<15} {'Score':<15}")
    print("-" * 80)
    
    detected_rows = []
    
    for algo_name, (row, score) in results.items():
        if row is not None:
            detected_rows.append(row)
            score_display = f"{score:.4f}" if isinstance(score, float) else str(score)
            print(f"{algo_name:<40} {str(row):<15} {score_display:<15}")
        else:
            print(f"{algo_name:<40} {'None':<15} {'N/A':<15}")
    
    print("\n" + "=" * 80)
    print("CONSENSUS ANALYSIS")
    print("=" * 80 + "\n")
    
    if detected_rows:
        from collections import Counter
        consensus = Counter(detected_rows)
        most_common = consensus.most_common(1)[0]
        
        print(f"Most agreed header row: {most_common[0]} (detected by {most_common[1]} algorithms)")
        print(f"\nDetection distribution:")
        for row, count in consensus.most_common():
            print(f"  Row {row}: {count} algorithms")
    
    print()


if __name__ == "__main__":
    excel_file = "/mnt/user-data/uploads/weekly_road_fuel_prices_030826.xlsx"
    
    # Load workbook
    wb = openpyxl.load_workbook(excel_file, data_only=True)
    ws = wb['Data']
    
    # Initialize detector
    detector = HeaderDetectionAlgorithms(ws, max_rows_to_check=20)
    
    # Run all algorithms
    results = detector.run_all_algorithms()
    
    # Print detailed results
    print_results(results)
    
    # Print header details of consensus row
    consensus_row = 8  # From manual inspection
    print("\n" + "=" * 80)
    print(f"HEADERS AT ROW {consensus_row}")
    print("=" * 80 + "\n")
    
    headers = [cell.value for cell in ws[consensus_row]]
    for i, header in enumerate(headers, 1):
        print(f"{i:2}. {header}")
